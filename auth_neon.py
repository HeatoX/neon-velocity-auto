"""One-click OAuth authorizer for Neon Velocity (Google Cloud Project #3)."""

from pathlib import Path
from google_auth_oauthlib.flow import InstalledAppFlow

ROOT = Path(__file__).resolve().parent
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]

def main() -> None:
    cs = ROOT / "brain" / "client_secrets_p3.json"
    if not cs.is_file():
        # Search Downloads for newest client_secret_*.json
        dl = sorted(Path.home().joinpath("Downloads").glob("client_secret_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not dl:
            raise FileNotFoundError("Descarga el client_secret_*.json del Proyecto 3 de Google Cloud en Descargas.")
        cs = dl[0]
    print(f"Using OAuth client: {cs}")
    flow = InstalledAppFlow.from_client_secrets_file(str(cs), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")
    out = ROOT / "brain" / "youtube_token.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(creds.to_json(), encoding="utf-8")
    print(f"✅ Token saved to {out}")

if __name__ == "__main__":
    main()
