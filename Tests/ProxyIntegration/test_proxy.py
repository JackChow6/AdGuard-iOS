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
with socket.socket() as server:
    server.bind(('127.0.0.1', 0))
    port = server.getsockname()[1]
    assert port not in blocked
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
    finally:
        proc.terminate()
        proc.wait(timeout=10)
