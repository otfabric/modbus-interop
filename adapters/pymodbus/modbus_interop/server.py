# SPDX-License-Identifier: MIT
"""The `server` command: a PyModbus asynchronous TCP server serving one fixture.

What is PyModbus and what is this adapter:

- Framing, decoding, the transaction handling, the datastore (SimDevice /
  SimData), the execution of FC01..FC06, FC15, FC16, FC22, FC23 and FC43/14,
  the encoding of every response and the exception responses are PyModbus.
- The adapter plugs into these extension points:
    * ``DefinePDU.add``, the PDU registry: PDU classes derived from the stock
      ones, whose ``build_response`` adds the unit identifier rule and the
      exact bounds of the two bit tables around the stock handler; and one
      class per function code the fixture device does not have, which answers
      "illegal function". PyModbus' own handlers of FC08, FC17, FC20, FC21
      and FC24 answer with built-in counters or dummy data (a fixed record,
      the queue 0, 1, 2, 3, "Pymodbus" as server ID); they are replaced by
      handlers that answer from the fixture with the library's PDU classes.
    * ``SimDevice(action=...)``: the exact bounds of the coil table for
      writes.
    * ``trace_connect``, ``trace_packet`` and ``trace_pdu`` (per connection)
      for the connection and request events.
"""

from __future__ import annotations

import asyncio
import json
import os
import signal
import sys

from pymodbus.constants import ExcCodes
from pymodbus.pdu import DefinePDU, FileRecord, ModbusControlBlock, ModbusDeviceIdentification, ModbusPdu
from pymodbus.pdu import data_message, diag_message, other_message
from pymodbus.server import ModbusTcpServer
from pymodbus.simulator import DataType, SimData, SimDevice

from . import ADAPTER
from .fixture import Fixture, FixtureError, load

SERVER_FUNCTIONS = [1, 2, 3, 4, 5, 6, 8, 15, 16, 17, 20, 21, 22, 23, 24, 43]
MAX_FILE_RESPONSE_BYTES = 0xF5  # byte count of an FC20 response (specification 6.14)
MAX_RECORD_NUMBER = 9999


def emit(event: dict) -> None:
    """Print one event as one JSON line on stdout."""
    sys.stdout.write(json.dumps(event, separators=(",", ":")) + "\n")
    sys.stdout.flush()


class Device:
    """The fixture device: what the request classes need to know."""

    def __init__(self, fixture: Fixture) -> None:
        self.fixture = fixture
        self.unit_id = fixture.unit_id
        self.coils = fixture.tables.get("coils")
        self.discrete_inputs = fixture.tables.get("discreteInputs")
        # File records and FIFO queues live here, outside the SimDevice: the
        # PyModbus datastore has no file or FIFO tables. One process, one
        # event loop: the state is shared by all connections.
        self.files = {number: list(records) for number, records in fixture.files.items()}
        self.fifos = {address: list(values) for address, values in fixture.fifos.items()}
        # Individual access (read code 4) is implemented by PyModbus: +128.
        self.conformity = 0x80 | fixture.conformity_level

    def bits_in_table(self, function: int, address: int, count: int) -> bool:
        """Whether a bit request lies entirely within its table."""
        block = self.discrete_inputs if function == 2 else self.coils
        return block is not None and block.contains(address, count)

    async def action(self, function, _start, address, _count, _registers, values):
        """SimDevice action: exact bounds of the coil table for writes.

        PyModbus stores bits in 16-bit registers and pads a bit block to
        register boundaries on both sides; the padding is addressable. The
        fixture rule is exception 2 for everything outside the block. For a
        write the number of bits is the length of ``values``; reads are
        checked in the request classes, which know the quantity.
        """
        if function in (5, 15) and values is not None:
            if not self.bits_in_table(function, address, len(values)):
                return ExcCodes.ILLEGAL_ADDRESS
        return None

    def simdevice(self) -> SimDevice:
        """The PyModbus datastore for the fixture: four separate tables."""
        tables = self.fixture.tables

        def bits(name):
            block = tables.get(name)
            if block is None:  # no such table: one never-reachable bit (see bits_in_table)
                return [SimData(0, values=[False], datatype=DataType.BITS)]
            return [SimData(block.address, values=list(block.values), datatype=DataType.BITS)]

        def registers(name):
            block = tables.get(name)
            if block is None:  # no such table: every address is invalid
                return [SimData(0, datatype=DataType.INVALID)]
            return [SimData(block.address, values=list(block.values), datatype=DataType.REGISTERS)]

        return SimDevice(
            self.unit_id,
            simdata=(bits("coils"), bits("discreteInputs"), registers("holdingRegisters"), registers("inputRegisters")),
            action=self.action,
            mcb=ModbusControlBlock(identity=ModbusDeviceIdentification(info=dict(self.fixture.objects)))
            if self.fixture.has_identification else None,
        )


class Served:
    """Mixin for the PDU classes registered with ``DefinePDU.add``.

    PyModbus has one class per function for the request and the response: a
    handler turns the request into the response in place. The mixin wraps the
    stock ``build_response``: unit identifier rule first, then the
    request-specific check, then PyModbus or the adapter's own ``respond``.
    """

    device: Device  # set once before the server starts

    def describe(self) -> dict:
        """Fields of the request event besides unitId, function and exception."""
        return {}

    def precheck(self) -> ExcCodes | None:
        """A check that comes before the stock handler."""
        return None

    async def respond(self, v_get, v_set) -> ModbusPdu:
        """The response: the stock handler, unless a class answers itself."""
        return await super().build_response(v_get, v_set)  # type: ignore[misc]

    def answered(self) -> ModbusPdu:
        """This PDU as the response, for a class that answers itself."""
        self.is_request = False
        return self  # type: ignore[return-value]

    async def build_response(self, v_get, v_set) -> ModbusPdu:
        if self.dev_id != self.device.unit_id:
            # Only unit identifier 0 gets here: PyModbus serves it with its
            # first device, and answers any other one itself.
            return self.respondExp(ExcCodes.GATEWAY_NO_RESPONSE)
        code = self.precheck()
        if code is not None:
            return self.respondExp(code)
        return await self.respond(v_get, v_set)


class ReadBits(Served):
    """FC01 and FC02."""

    def describe(self):
        return {"address": self.address, "quantity": self.count}

    def precheck(self):
        if not self.device.bits_in_table(self.function_code, self.address, self.count):
            return ExcCodes.ILLEGAL_ADDRESS
        return None


class ReadCoils(ReadBits, data_message.PDUreadCoils):
    pass


class ReadDiscreteInputs(ReadBits, data_message.PDUreadDiscreteInputs):
    pass


class ReadRegisters(Served):
    """FC03 and FC04."""

    def describe(self):
        return {"address": self.address, "quantity": self.count}


class ReadHoldingRegisters(ReadRegisters, data_message.PDUreadHoldingRegisters):
    pass


class ReadInputRegisters(ReadRegisters, data_message.PDUreadInputRegisters):
    pass


class WriteSingleCoil(Served, data_message.PDUwriteSingleCoil):
    def describe(self):
        return {"address": self.address, "quantity": 1, "bits": [bool(b) for b in self.bits[:1]]}


class WriteSingleRegister(Served, data_message.PDUwriteSingleRegister):
    def describe(self):
        return {"address": self.address, "quantity": 1, "registers": list(self.registers[:1])}


class WriteMultipleCoils(Served, data_message.PDUwriteMultipleCoils):
    def describe(self):
        return {"address": self.address, "quantity": self.count, "bits": [bool(b) for b in self.bits]}


class WriteMultipleRegisters(Served, data_message.PDUwriteMultipleRegisters):
    def describe(self):
        return {"address": self.address, "quantity": self.count, "registers": list(self.registers)}


class MaskWriteRegister(Served, data_message.PDUmaskWriteRegister):
    def describe(self):
        return {"address": self.address, "quantity": 1, "andMask": self.and_mask, "orMask": self.or_mask}


class ReadWriteMultipleRegisters(Served, data_message.PDUreadWriteMultipleRegisters):
    """FC23: undo the write when the request ends in an exception response.

    PyModbus writes first and reads afterwards, so a request whose write
    range is valid and whose read range is not has changed the registers by
    the time it is answered with exception 2. The fixture rule is that such
    a request writes nothing: the registers are put back through the
    datastore interface of the library.
    """

    def describe(self):
        return {
            "address": self.address,
            "quantity": self.count,
            "writeAddress": self.write_address,
            "writeRegisters": list(self.registers),
        }

    async def respond(self, v_get, v_set):
        before = await v_get(self.dev_id, 3, self.write_address, len(self.registers))
        response = await super().respond(v_get, v_set)
        if response.isError() and isinstance(before, list):
            await v_set(self.dev_id, 16, self.write_address, before)
        return response


class ReadDeviceIdentification(Served, diag_message.PDUreadDeviceInformation):
    """FC43 with MEI type 14. PyModbus answers any other MEI type with
    "illegal function" itself."""

    async def respond(self, v_get, v_set):
        # PyModbus always announces conformity level 0x83; the fixture rule is
        # the level of the highest category the device has objects for.
        self.conformity = self.device.conformity
        return await super().respond(v_get, v_set)


class ReturnQueryData(Served, diag_message.PDUreturnQueryData):
    """FC08 sub-function 0 echoes the request; every other sub-function is
    not a function of the fixture device."""

    @classmethod
    def calculatePduSize(cls, is_request, data):
        # PyModbus takes no request without data; the echo has no such rule.
        return len(data) if len(data) >= 4 else 0


class ReportServerId(Served, other_message.PDUreportDeviceId):
    """FC17 from the fixture: a one-byte server ID and the run indicator."""

    async def respond(self, v_get, v_set):
        server_id, run = self.device.fixture.server_id
        self.identifier = bytes([server_id])
        self.status = run
        return self.answered()


class ReadFileRecord(Served, other_message.PDUreadFileRecord):
    """FC20 on the fixture's files."""

    async def respond(self, v_get, v_set):
        if not self.records:
            return self.respondExp(ExcCodes.ILLEGAL_VALUE)
        answers = []
        size = 0
        for record in self.records:
            count = record.record_length  # the decoder sets the number of registers
            if count < 1:
                return self.respondExp(ExcCodes.ILLEGAL_VALUE)
            size += 2 + 2 * count
            if size > MAX_FILE_RESPONSE_BYTES:
                return self.respondExp(ExcCodes.ILLEGAL_VALUE)
            records = self.device.files.get(record.file_number)
            first = record.record_number
            if records is None or first > MAX_RECORD_NUMBER or first + count > len(records):
                return self.respondExp(ExcCodes.ILLEGAL_ADDRESS)
            data = b"".join(value.to_bytes(2, "big") for value in records[first:first + count])
            answers.append(FileRecord(record_data=data))
        self.records = answers
        return self.answered()


class WriteFileRecord(Served, other_message.PDUwriteFileRecord):
    """FC21 on the fixture's files: every sub-request is checked before any
    is written; the response is the echo of the request."""

    async def respond(self, v_get, v_set):
        if not self.records:
            return self.respondExp(ExcCodes.ILLEGAL_VALUE)
        for record in self.records:
            count = record.record_length  # the decoder sets the number of registers
            if count < 1 or len(record.record_data) != 2 * count:
                return self.respondExp(ExcCodes.ILLEGAL_VALUE)
            records = self.device.files.get(record.file_number)
            first = record.record_number
            if records is None or first > MAX_RECORD_NUMBER or first + count > len(records):
                return self.respondExp(ExcCodes.ILLEGAL_ADDRESS)
        for record in self.records:
            data = record.record_data
            values = [int.from_bytes(data[i:i + 2], "big") for i in range(0, len(data), 2)]
            self.device.files[record.file_number][record.record_number:record.record_number + len(values)] = values
        return self.answered()


class ReadFifoQueue(Served, other_message.PDUreadFifoQueue):
    """FC24 from the fixture's queues; reading does not empty a queue."""

    async def respond(self, v_get, v_set):
        values = self.device.fifos.get(self.address)
        if values is None:
            return self.respondExp(ExcCodes.ILLEGAL_ADDRESS)
        self.values = list(values)
        return self.answered()


class IllegalFunction(Served, ModbusPdu):
    """A function code, or a sub-function, the fixture device does not have.
    The answer does not depend on the data, so every length is accepted."""

    @classmethod
    def calculatePduSize(cls, is_request, data):
        return len(data)

    def from_bytes(self, data):
        return None

    def precheck(self):
        return ExcCodes.ILLEGAL_FUNCTION


def register_classes(fixture: Fixture) -> None:
    """Put a class for every function code 1..127 into PyModbus' registry."""
    classes = [
        ReadCoils, ReadDiscreteInputs, ReadHoldingRegisters, ReadInputRegisters,
        WriteSingleCoil, WriteSingleRegister, WriteMultipleCoils, WriteMultipleRegisters,
        MaskWriteRegister, ReadWriteMultipleRegisters,
        ReadFileRecord, WriteFileRecord, ReadFifoQueue,
    ]
    # The stock classes of the other diagnostic sub-functions answer from
    # built-in counters. A sub-function without a class is answered with
    # "illegal function" by PyModbus, so only sub-function 0 is kept. The
    # class of the function code picks the sub-function, so it comes last.
    DefinePDU.pdu_sub_table[ReturnQueryData.function_code] = {}
    classes.append(ReturnQueryData)
    if fixture.server_id is not None:
        classes.append(ReportServerId)
    if fixture.has_identification:
        classes.append(ReadDeviceIdentification)
    served = {cls.function_code for cls in classes}
    # The stock classes for exception status, event counters and so on are
    # not functions of the fixture device.
    for function in range(1, 128):
        if function not in served:
            classes.append(type(f"IllegalFunction{function}", (IllegalFunction,), {"function_code": function}))
    for cls in classes:
        DefinePDU.add(cls)


class Server(ModbusTcpServer):
    """ModbusTcpServer with connection events that carry the peer address and
    an event for every request."""

    def callback_new_connection(self):
        handler = super().callback_new_connection()
        peer = {"value": "unknown"}
        requests: dict[int, dict] = {}  # transaction identifier -> fields of the request event
        frame = {"last": b""}

        def on_connect(connected: bool) -> None:
            if connected:
                name = handler.transport.get_extra_info("peername") if handler.transport else None
                if name:
                    host = f"[{name[0]}]" if ":" in name[0] else name[0]
                    peer["value"] = f"{host}:{name[1]}"
                emit({"event": "connection-opened", "peer": peer["value"]})
            else:
                emit({"event": "connection-closed", "peer": peer["value"]})

        def on_packet(sending: bool, data: bytes) -> bytes:
            if not sending:
                frame["last"] = bytes(data)
            return data

        def on_pdu(sending: bool, pdu: ModbusPdu) -> ModbusPdu:
            if not sending:
                # A handler turns the request into the response in place, so
                # what the event says about the request is taken here.
                requests[pdu.transaction_id] = {
                    "function": pdu.function_code & 0x7F,
                    **(pdu.describe() if isinstance(pdu, Served) else {}),
                }
                return pdu
            event = {"event": "request", "unitId": pdu.dev_id}
            fields = requests.pop(pdu.transaction_id, None)
            if fields is not None:
                event.update(fields)
            elif len(frame["last"]) >= 8:
                # PyModbus could not frame the request (a length or a
                # sub-function it does not know) and answers it while it
                # receives, without a request PDU.
                event["function"] = frame["last"][7]
            event["exception"] = int(pdu.exception_code) if pdu.isError() else None
            emit(event)
            return pdu

        handler.trace_connect = on_connect
        handler.trace_packet = on_packet
        handler.trace_pdu = on_pdu
        return handler


async def serve(fixture: Fixture, bind_address: str, port: int, ready_file: str) -> int:
    device = Device(fixture)
    Served.device = device
    register_classes(fixture)
    try:
        server = Server(device.simdevice(), address=(bind_address, port))
        await server.serve_forever(background=True)
    except (RuntimeError, OSError, TypeError, ValueError) as exc:
        print(f"modbus-interop: cannot listen on {bind_address}:{port}: {exc}", file=sys.stderr)
        return 1

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    try:
        directory = os.path.dirname(ready_file)
        if directory:
            os.makedirs(directory, exist_ok=True)
        with open(ready_file, "w", encoding="ascii") as handle:
            handle.write("ready\n")
    except OSError as exc:
        print(f"modbus-interop: cannot write the readiness file {ready_file}: {exc}", file=sys.stderr)
        await server.shutdown()
        return 1
    emit({
        "event": "ready",
        "adapter": ADAPTER,
        "address": f"{bind_address}:{port}",
        "fixture": fixture.name,
        "unitId": fixture.unit_id,
    })

    await stop.wait()
    try:
        os.unlink(ready_file)
    except OSError:
        pass
    await server.shutdown()
    emit({"event": "stopped"})
    return 0


def run(fixture_path: str, bind_address: str, port: int, ready_file: str) -> int:
    """Entry point of the `server` command; returns the exit code."""
    try:
        fixture = load(fixture_path)
    except FixtureError as exc:
        print(f"modbus-interop: invalid fixture: {exc}", file=sys.stderr)
        return 4
    return asyncio.run(serve(fixture, bind_address, port, ready_file))
