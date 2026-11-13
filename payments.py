"""金流介面。

目前使用 MockGateway（模擬付款，不經手任何真實卡號）。
正式上線請改接台灣金流商，例如：
  - 綠界 ECPay：https://developers.ecpay.com.tw/
  - 藍新 NewebPay、TapPay、或 Stripe
做法是實作同樣的 create_payment / verify 介面：
  1. create_payment 產生金流商的付款頁參數（含 CheckMacValue 簽章），前端導向金流商頁面。
  2. 金流商付款完成後以 server-to-server 方式呼叫你的 callback（ReturnURL），
     在 callback 內「驗證簽章」後才把訂單改成已付款 —— 絕不能只相信前端回傳的結果。
"""
import secrets

PLANS = {
    "pro_month": {"name": "Pro 月方案", "amount": 99, "days": 30},
    "pro_year": {"name": "Pro 年方案", "amount": 990, "days": 365},
}


class MockGateway:
    name = "mock"

    def create_payment(self, order_no: str, amount: int) -> dict:
        return {"gateway": self.name, "order_no": order_no, "amount": amount}

    def charge(self, order_no: str, amount: int, test_card: str) -> tuple[bool, str]:
        """模擬扣款：測試卡 4242 結尾成功、0000 結尾失敗。卡號不會被儲存。"""
        digits = "".join(ch for ch in test_card if ch.isdigit())
        if digits.endswith("0000"):
            return False, "卡片被拒絕（模擬）"
        return True, "MOCK-" + secrets.token_hex(6).upper()


gateway = MockGateway()
