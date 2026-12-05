// SPDX-License-Identifier: MIT

package main

import (
	"io"
	"net"
	"strings"
	"testing"
	"time"

	"github.com/otfabric/go-modbus"
)

// A peer that answers with another unit identifier: no reference server does,
// so clientUnitIdCheck is verified here instead of in tests/cases.tsv.
func TestClientRejectsAnotherUnitIdentifier(t *testing.T) {
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = ln.Close() }()
	go func() {
		conn, err := ln.Accept()
		if err != nil {
			return
		}
		defer func() { _ = conn.Close() }()
		request := make([]byte, 12)
		if _, err := io.ReadFull(conn, request); err != nil {
			return
		}
		// FC03, one register, from unit identifier + 1.
		_, _ = conn.Write([]byte{request[0], request[1], 0, 0, 0, 5, request[6] + 1, 3, 2, 0, 1})
	}()

	f := parseFlags([]string{"--address", "0", "--quantity", "1"})
	op := readRegisters(3, 0)(f)
	if err := f.finish(); err != nil {
		t.Fatal(err)
	}
	res := &result{}
	code := exchange(res, op, "tcp://"+ln.Addr().String(), 1, 1, time.Second, time.Second)
	if code != exitFailed || res.Error == nil || res.Error.Code != "invalid-response" {
		t.Fatalf("exit %d, error %+v, want exit 1 and invalid-response", code, res.Error)
	}
}

// A --connect-timeout-ms or --timeout-ms above go-modbus's MaxTimeout (10
// minutes; DialTimeout since go-modbus v1.33.0, Timeout since v1.32.0) fails
// with go-modbus's configuration error, before anything is dialled.
func TestTimeoutsAboveTheModbusCap(t *testing.T) {
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	addr := ln.Addr().String()
	_ = ln.Close()
	over := modbus.MaxTimeout + time.Millisecond
	for _, tc := range []struct {
		field            string
		connect, timeout time.Duration
	}{
		{"DialTimeout", over, time.Second},
		{"Timeout", time.Second, over},
	} {
		f := parseFlags([]string{"--address", "0", "--quantity", "1"})
		op := readRegisters(3, 0)(f)
		if err := f.finish(); err != nil {
			t.Fatal(err)
		}
		res := &result{}
		code := exchange(res, op, "tcp://"+addr, 1, 1, tc.connect, tc.timeout)
		if code != exitFailed || res.Error == nil || res.Error.Code != "failed" || !strings.Contains(res.Error.Message, tc.field) || res.Connected {
			t.Errorf("%s above MaxTimeout: exit %d, %+v, connected %v; want exit %d, failed, naming %s, not connected", tc.field, code, res.Error, res.Connected, exitFailed, tc.field)
		}
	}
}
