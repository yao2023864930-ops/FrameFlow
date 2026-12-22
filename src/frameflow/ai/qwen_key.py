"""Keep DashScope separate from any other provider in Windows Credential Manager."""
import os

import keyring


SERVICE = "FrameFlow.Qwen"
ACCOUNT = "dashscope_api_key"


def load_key() -> str:
    try:
        saved = keyring.get_password(SERVICE, ACCOUNT)
    except Exception:
        saved = None
    return (saved or os.environ.get("DASHSCOPE_API_KEY", "")).strip()


def save_key(value: str) -> None:
    token = value.strip()
    if not token.startswith("sk-") or len(token) < 16 or not token.isascii() or not token.isprintable() or " " in token:
        raise ValueError("请填写完整的百炼 API Key。")
    if os.name == "nt":
        from keyring.backends.Windows import WinVaultKeyring
        if not isinstance(keyring.get_keyring(), WinVaultKeyring):
            raise RuntimeError("Windows 凭据管理器不可用。")
    keyring.set_password(SERVICE, ACCOUNT, token)
