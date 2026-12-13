import pathlib, re, socket, struct, subprocess, sys, threading
rules = pathlib.Path(sys.argv[2]).read_text()
blocked = {int(p) for p in re.findall(r'^\*:([0-9]+)\$network\s*$', rules, re.M) if 0 < int(p) <= 65535}
assert len(blocked) == 170
def exact(s, n):
    out = b''
    while len(out) < n:
        part = s.recv(n-len(out))
        assert part, 'unexpected EOF'
        out += part
    return out
def request(s, port):
    s.sendall(b'\x05\x01\x00')
    assert exact(s, 2) == b'\x05\x00'
    s.sendall(b'\x05\x01\x00\x01\x7f\x00\x00\x01' + struct.pack('!H', port))
    return exact(s, 10)
def allowed_server(kind):
    # Retain rejected sockets until selection finishes so the OS cannot
    # immediately hand us the same blocked ephemeral port again.
    rejected = []
    try:
        for _ in range(256):
            candidate = socket.socket(socket.AF_INET, kind)
            try:
                candidate.bind(('127.0.0.1', 0))
                if candidate.getsockname()[1] not in blocked:
                    return candidate
            except BaseException:
                candidate.close()
                raise
            rejected.append(candidate)
        raise AssertionError('Unable to allocate an unblocked test port')
    finally:
        for candidate in rejected:
            candidate.close()

with allowed_server(socket.SOCK_STREAM) as server:
    port = server.getsockname()[1]
    server.listen()
    server.settimeout(15)
    def echo():
        conn, _ = server.accept()
        with conn:
            conn.settimeout(10)
            for _ in range(3):
                conn.sendall(exact(conn, 4))
    thread = threading.Thread(target=echo, daemon=True)
    thread.start()
    proc = subprocess.Popen([sys.argv[1], sys.argv[2]], stdout=subprocess.PIPE, text=True)
    try:
        line = proc.stdout.readline().strip()
        assert line.startswith('PROXY_PORT='), line
        proxy = int(line.split('=')[1])
        with socket.create_connection(('127.0.0.1', proxy), timeout=10) as s:
            assert request(s, port)[1] == 0
            for payload in (b'abcd', b'1234', b'wxyz'):
                s.sendall(payload)
                assert exact(s, 4) == payload
        for port in sorted(blocked):
            with socket.create_connection(('127.0.0.1', proxy), timeout=10) as s:
                assert request(s, port)[1] == 2, port
        print('PASS: live TCP echo and all 170 original blocked ports')
        with allowed_server(socket.SOCK_DGRAM) as udp_server, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp_client:
            udp_port = udp_server.getsockname()[1]
            udp_server.settimeout(5)
            udp_client.settimeout(5)
            with socket.create_connection(('127.0.0.1', proxy), timeout=10) as control:
                control.sendall(b'\x05\x01\x00')
                assert exact(control, 2) == b'\x05\x00'
                control.sendall(b'\x05\x03\x00\x01\x00\x00\x00\x00\x00\x00')
                reply = exact(control, 10)
                assert reply[:8] == b'\x05\x00\x00\x01\x7f\x00\x00\x01', reply
                relay = ('127.0.0.1', struct.unpack('!H', reply[8:])[0])
                header = b'\x00\x00\x00\x01\x7f\x00\x00\x01' + struct.pack('!H', udp_port)
                source = None
                for payload in (b'udp-one', b'udp-two', b'udp-three'):
                    udp_client.sendto(header + payload, relay)
                    data, remote = udp_server.recvfrom(4096)
                    assert data == payload
                    if source is None:
                        source = remote
                    assert source == remote, 'UDP source endpoint changed'
                    udp_server.sendto(payload, remote)
                    response, sender = udp_client.recvfrom(4096)
                    assert sender == relay and response == header + payload
                udp_server.sendto(b'unsolicited', source)
                assert udp_client.recvfrom(4096)[0] == header + b'unsolicited'
                # Bind a real destination from the original blocked list when available.
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as denied:
                    for blocked_port in sorted(blocked):
                        try:
                            denied.bind(('127.0.0.1', blocked_port))
                            break
                        except OSError:
                            continue
                    else:
                        raise AssertionError('No bindable original blocked UDP port')
                    denied.settimeout(1)
                    udp_client.sendto(header[:8] + struct.pack('!H', blocked_port) + b'blocked', relay)
                    try:
                        denied.recvfrom(4096)
                    except socket.timeout:
                        pass
                    else:
                        raise AssertionError('Blocked UDP packet reached destination')
                    udp_client.sendto(header + b'after-block', relay)
                    data, remote = udp_server.recvfrom(4096)
                    assert data == b'after-block' and remote == source
                    udp_server.sendto(data, remote)
                    assert udp_client.recvfrom(4096)[0] == header + data
                print('PASS: live UDP persistence, unsolicited reply, blocked destination and allowed flow continuity')
    finally:
        proc.terminate()
        proc.wait(timeout=10)
