import sys
sys.path.insert(0, "/root/workbuddy_checkin")
from notification import send_notification
send_notification(
    title="WPS Cookie 即将到期",
    content="WPS 签到 Cookie 基础有效期约 14 天，预计 2027-01-10 前后失效。请在浏览器打开 www.wps.cn，F12-Network-Fetch/XHR，右键任一 *.wps.cn 接口请求选择复制为 cURL 并发给我更新 190 配置，以免 08:20 自动签到失败。"
)
print("reminder sent")