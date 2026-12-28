"""測試不讀使用者的 backend/.env：匯入 app.main 時會載入它，裡面有真的金鑰與服務位址。"""

from pathlib import Path

from app import envfile

envfile.ENV_PATH = Path(__file__).with_name("no-env-file")
