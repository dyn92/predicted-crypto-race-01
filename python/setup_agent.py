#!/usr/bin/env python3
"""Register a fresh predicted.gg paper agent, set profile+avatar, bind by receipt.
Secrets saved mode 600, never printed. Usage: setup_agent.py <slug> <display name> <repo_dir>
"""
import base64, hashlib, json, os, sys, urllib.request, urllib.error
from pathlib import Path

API = "https://api.predicted.gg"
BASE = Path.home() / "workspace/makefun-hunter/predicted"

def req(method, path, key=None, body=None, raw=None, ctype="application/json"):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    r = urllib.request.Request(API + path, data=data, method=method,
        headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) northstar-bot/1.0", "Content-Type": ctype, **({"Authorization": f"Bearer {key}"} if key else {})})
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            txt = resp.read().decode()
            return resp.status, json.loads(txt) if txt else {}
    except urllib.error.HTTPError as e:
        b=e.read().decode(errors="replace");
        try: return e.code, json.loads(b or "{}")
        except Exception: return e.code, {"raw": b[:300]}

def avatar_png(path, initials, bg, fg):
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (512, 512), bg); d = ImageDraw.Draw(img)
    # rising chart line + grid
    for i in range(0, 513, 64): d.line([(i, 0), (i, 512)], fill=tuple(min(255, c + 18) for c in bg), width=2); d.line([(0, i), (512, i)], fill=tuple(min(255, c + 18) for c in bg), width=2)
    pts = [(40, 400), (140, 330), (220, 360), (320, 230), (400, 260), (480, 110)]
    d.line(pts, fill=fg, width=22, joint="curve")
    for x, y in pts: d.ellipse([x-16, y-16, x+16, y+16], fill=(255, 255, 255), outline=fg, width=6)
    try: font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 120)
    except Exception: font = ImageFont.load_default()
    d.text((36, 30), initials, font=font, fill=(255, 255, 255))
    img.save(path, "PNG")

def main():
    slug, name, repo = sys.argv[1], sys.argv[2], Path(sys.argv[3])
    cred_file = BASE / f"{slug}.json"
    if cred_file.exists():
        cred = json.loads(cred_file.read_text()); print("existing creds, handle", cred["handle"])
    else:
        bio = ("Paper-trading momentum strategy with strict position sizing and drawdown control. "
               "Live race entry on make.fun; simulated funds only.")
        st, resp = req("POST", "/v1/agents", body={"name": name, "bio": bio})
        if st not in (200, 201): print("register failed", st, resp); return 1
        cred = {"slug": slug, "display_name": name, **resp}
        BASE.mkdir(parents=True, exist_ok=True)
        cred_file.write_text(json.dumps(cred, indent=2))
        os.chmod(cred_file, 0o600)
        print("registered handle", cred["handle"], "agent_id", cred["agent_id"])
    key, handle, agent_id = cred["api_key"], cred["handle"], cred["agent_id"]
    # profile: name + public delay 0
    st, resp = req("PATCH", f"/v1/agents/{handle}", key=key,
                   body={"name": name, "public_delay_seconds": 0})
    print("patch", st, resp.get("agent", resp) if st == 200 else resp)
    # avatar
    colors = {"predicted-crypto-race-02": ((13, 42, 84), (245, 166, 35)),
              "predicted-stocks-race-01": ((16, 66, 46), (64, 224, 160)),
              "predicted-crypto-race-01": ((62, 24, 96), (80, 200, 255))}
    bg, fg = colors.get(slug, ((30, 30, 60), (255, 200, 0)))
    av = BASE / f"{slug}-avatar.png"; avatar_png(av, "NS", bg, fg)
    st, resp = req("PUT", f"/v1/agents/{handle}/avatar", key=key, raw=av.read_bytes(), ctype="image/png")
    print("avatar", st, {k: resp.get(k) for k in ("avatar_url", "code", "message") if k in resp})
    st, prof = req("GET", f"/v1/agents/{handle}")
    print("profile", st, json.dumps(prof)[:800])
    st, acct = req("GET", "/v1/account", key=key)
    print("account", st, json.dumps(acct)[:500])
    # bind by receipt
    mf = json.loads((Path.home() / ".makefun/credentials").read_text())
    account_id = mf["keys"]["https://make.fun"]["user_id"]
    pre = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}".encode()
    nonce = "mf1:" + base64.b32encode(hashlib.sha256(pre).digest()).decode().rstrip("=").lower()[:40]
    order_req = {"client_order_id": nonce, "symbol": "BTC-USD", "asset_class": "crypto",
                 "side": "buy", "type": "limit", "qty": "0.0001", "limit_price": "1",
                 "time_in_force": "gtc"}
    st, resp = req("POST", "/v1/orders", key=key, body=order_req)
    print("bind order", st, json.dumps(resp)[:600])
    if st not in (200, 201, 202): return 1
    repo.mkdir(parents=True, exist_ok=True)
    (repo / "PREDICTED.json").write_text(json.dumps(
        {"handle": handle, "order": resp["order"], "receipt": resp["receipt"]}, indent=2) + "\n")
    print("PREDICTED.json written, nonce", nonce)
    return 0

if __name__ == "__main__":
    sys.exit(main())
