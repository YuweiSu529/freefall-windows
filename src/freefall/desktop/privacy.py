"""Data minimization shared by the desktop UI and its child process."""

import re

from ..redact import redact, scrub_long_tokens

PRIVATE = re.compile(
    r"密码|口令|验证码|验证代码|动态码|支付码|密钥|密保|银行卡|身份证|信用卡|账号登录|登录凭证|"
    r"密码重置|单点登录|短信验证|扫码登录|安全验证|授权码|身份验证|私钥|助记词|"
    r"pass(?:word|code|phrase)|\b(?:otp|totp|pin|cvv|cvc|2fa|mfa|authorization|bearer|secret|token)\b|"
    r"api[ _-]?key|access[_ -]?token|private[_ -]?key|one.time.code|verification.code|sign.in.to|log.in.to",
    re.I,
)
_EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
_NUMBER = re.compile(r"(?<!\d)(?:\d[ \-]?){10,19}[xX]?(?!\d)")
_SECRET = re.compile(r"(?i)(?:sk-|gh[pousr]_|eyJ)[a-z0-9_.\-]{12,}")
_WRITE = re.compile(
    r"发送|发给|发出|回复|提交|删除|清空|移除|转账|支付|付款|下单|购买|发布|签署|确认订单|审批|撤回|"
    r"上传|保存|修改|编辑|写入|填写|注册|注销|关闭|转发|取消订单|创建|新建|同步|粘贴|执行脚本|"
    r"\b(send|post|submit|purchase|checkout|buy|pay|delete|remove|approve|sign|reply|publish|"
    r"forward|upload|save|edit|create|write|insert|type|paste|transfer|order)\b",
    re.I,
)


def sensitive(text: str) -> bool:
    return bool(PRIVATE.search(text or "") or _SECRET.search(text or ""))


def clean(text: str, limit: int = 2000) -> str:
    value = str(text or "").replace("\x00", "").strip()
    if not value:
        return ""
    # Do not retain a prefix of a password or the next line of a pasted credential block.
    if sensitive(value) or re.fullmatch(r"\d{4,8}", value):
        return "敏感内容已隐藏"
    value = scrub_long_tokens(redact(value))
    value = re.sub(r"(https?://[^/?#\s]+)[/?#][^\s]*", r"\1/…", value, flags=re.I)
    value = _EMAIL.sub("[邮箱已隐藏]", value)
    value = _NUMBER.sub("[号码已隐藏]", value)
    return value[:limit] + ("…" if len(value) > limit else "")


def risky(text: str) -> bool:
    return sensitive(text) or bool(_WRITE.search(text or ""))
