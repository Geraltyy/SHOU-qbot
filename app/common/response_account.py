"""
配置可用于回消息的 QQ 账号和对应 HTTP API 端口。
"""
class ResponseAccounts:

    RESPONSE_ACCOUNTS = config.RESPONSE_ACCOUNTS

    def get_response_accounts(self):
        return RESPONSE_ACCOUNTS
