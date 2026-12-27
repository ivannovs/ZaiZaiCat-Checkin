import sys
sys.path.insert(0, "/root/workbuddy_checkin")
from notification import send_notification
send_notification(
    title="Agent Router 会话即将到期",
    content="GitHub user_session 将于 2027-01-09 到期，请重新登录 github.com 并把新的 user_session 更新到 190，以免 20:40 自动签到失败。"
)
print("reminder sent")