"""遗留代码示例 - 用于演示多Agent重构系统."""

__all__ = ["UserManager"]


class UserManager:
    """遗留代码 - 用户管理模块（强耦合、无测试、高复杂度）.

    问题清单：
    1. 所有逻辑堆积在一个类中（God Class）
    2. 缺乏输入验证的统一抽象
    3. 硬编码的ID生成
    4. 通知逻辑直接耦合在业务代码中
    5. 没有数据访问层
    6. 删除操作为硬删除，无审计日志
    """

    def __init__(self):
        self.users = []
        self.db = None  # 预留但未使用

    def create_user(self, data):
        if not data.get("name"):
            raise ValueError("Name required")
        if not data.get("email"):
            raise ValueError("Email required")
        if data["name"] and len(data["name"]) > 100:
            raise ValueError("Name too long")
        if "@" not in data["email"]:
            raise ValueError("Invalid email")

        # 重复检查 - O(n)复杂度
        for u in self.users:
            if u["email"] == data["email"]:
                raise ValueError("Email already exists")

        user = {
            "id": len(self.users) + 1,  # 硬编码ID
            "name": data["name"],
            "email": data["email"],
            "role": data.get("role", "user"),
        }
        self.users.append(user)

        # 通知逻辑耦合
        if user["role"] == "admin":
            print("Admin created, sending notification...")

        return user

    def find_users(self, query):
        results = self.users
        if query.get("name"):
            results = [u for u in results if query["name"] in u["name"]]
        if query.get("email"):
            results = [u for u in results if query["email"] in u["email"]]
        if query.get("role"):
            results = [u for u in results if u["role"] == query["role"]]
        return results

    def delete_user(self, user_id):
        for i, u in enumerate(self.users):
            if u["id"] == user_id:
                return self.users.pop(i)
        raise ValueError("User not found")

    def update_user(self, user_id, data):
        for u in self.users:
            if u["id"] == user_id:
                u.update(data)  # 无字段白名单
                return u
        raise ValueError("User not found")
