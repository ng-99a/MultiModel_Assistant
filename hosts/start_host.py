"""Run this on a Kaggle notebook, after checking the current platform terms, to host an open model behind a token-protected URL.
    python start_host.py [--model gpt-oss:20b] [--port 8000]
It installs and starts Ollama, pulls the model, starts a small auth proxy, opens a free Cloudflare quick tunnel and prints:
    URL and TOKEN  ->  on your laptop:  python3 sim pool host add NAME URL TOKEN
Only code and research prompts should ever go to a hosted endpoint (the pool's privacy guard already blocks passwords, keys and audio words)."""
import hmac, http.server, json, os, re, secrets, shutil, subprocess, sys, threading, time, urllib.request, urllib.error

def notify(topic, message):
    if not topic:
        return
    try:
        urllib.request.urlopen(
            urllib.request.Request(
                "https://ntfy.sh/" + topic,
                message.encode("utf-8"),
                method="POST",
            ),
            timeout=15,
        ).close()
    except (OSError, urllib.error.URLError) as exc:
        print(f"host lifecycle notification failed: {type(exc).__name__}", flush=True)


def make_proxy(upstream, token, port=0):
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def go(self):
            got = self.headers.get("Authorization", "").removeprefix("Bearer ").strip()
            if not (got and hmac.compare_digest(got.encode(), token.encode())):
                b = b'{"error":"bad token"}'; self.send_response(401); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b); return
            n = int(self.headers.get("Content-Length") or 0)
            if n > 2_000_000:
                self.send_response(413); self.send_header("Content-Length", "0"); self.end_headers(); return
            body = self.rfile.read(n) if n else None
            rq = urllib.request.Request(upstream + self.path, body, {"Content-Type": "application/json"}, method=self.command)
            try:
                with urllib.request.urlopen(rq, timeout=600) as r: code, data = r.status, r.read()
            except urllib.error.HTTPError as e: code, data = e.code, e.read()
            except Exception: code, data = 502, b'{"error":"upstream down"}'
            self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
        do_GET = do_POST = go
    return http.server.ThreadingHTTPServer(("127.0.0.1", port), H)

def sh(cmd, **k): return subprocess.run(cmd, shell=True, **k)

def install_ollama():
    """Official installer when zstd exists; otherwise unpack the .tar.zst release with Python's zstandard (Kaggle images lack the zstd binary)."""
    print("installing ollama ...", flush=True)
    if not shutil.which("zstd"):
        sh("apt-get update -qq > /dev/null 2>&1; apt-get install -y -qq zstd > /dev/null 2>&1")
    if shutil.which("zstd"):
        sh("curl -fsSL https://ollama.com/install.sh | sh", check=True); return
    sh(f"{sys.executable} -m pip install -q zstandard", check=True)
    import tarfile, zstandard
    urllib.request.urlretrieve("https://ollama.com/download/ollama-linux-amd64.tar.zst", "/tmp/ollama.tar.zst")
    with open("/tmp/ollama.tar.zst", "rb") as f, zstandard.ZstdDecompressor().stream_reader(f) as r, tarfile.open(fileobj=r, mode="r|") as t:
        t.extractall("/usr/local")
    print("ollama unpacked to /usr/local", flush=True)

def main():
    a = sys.argv[1:]
    model = a[a.index("--model") + 1] if "--model" in a else "gpt-oss:20b"
    port = int(a[a.index("--port") + 1]) if "--port" in a else 8000
    hours = float(a[a.index("--hours") + 1]) if "--hours" in a else 0
    if not 0 < hours < float("inf"):
        raise SystemExit("--hours must be a finite positive number")
    topic = a[a.index("--notify") + 1] if "--notify" in a else None
    token = os.environ.get("HOST_TOKEN") or secrets.token_urlsafe(24)
    started_at = time.time()
    ollama = srv = p = None
    notify(topic, f"SIM_HOST_STARTED:{started_at:.3f}")
    try:
        if not shutil.which("ollama"):
            install_ollama()
        ollama = subprocess.Popen(["ollama", "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(60):
            try:
                urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=2).close()
                break
            except (OSError, urllib.error.URLError):
                time.sleep(2)
        print(f"pulling {model} ...", flush=True)
        sh(f"ollama pull {model}", check=True)
        srv = make_proxy("http://127.0.0.1:11434", token, port)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        if not shutil.which("cloudflared"):
            sh("curl -fsSL -o cloudflared https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 && chmod +x cloudflared", check=True)
        exe = shutil.which("cloudflared") or "./cloudflared"
        p = subprocess.Popen([exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        url = None
        for line in p.stdout:
            match = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
            if match:
                url = match.group(0) + "/v1"
                print(f"\nURL   {url}\nMODEL {model}\nOn your laptop:  python3 sim pool host add NAME {url} <token>\nKeep this running; the URL dies when the session ends.\n", flush=True)
                break
        if url is None:
            raise RuntimeError("cloudflared exited without announcing a tunnel URL")
        end = started_at + hours * 3600
        while p.poll() is None and time.time() < end:
            notify(topic, url)
            time.sleep(min(60, max(0, end - time.time())))
    finally:
        if p is not None and p.poll() is None:
            p.terminate()
            p.wait(timeout=15)
        if srv is not None:
            srv.shutdown()
            srv.server_close()
        if ollama is not None and ollama.poll() is None:
            ollama.terminate()
            ollama.wait(timeout=15)
        notify(topic, f"SIM_HOST_STOPPED:{time.time():.3f}")

if __name__ == "__main__":
    main()
