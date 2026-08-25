import os
import sys

import oracledb
from dotenv import load_dotenv


load_dotenv()


def main():
    try:
        with oracledb.connect(
            user=os.getenv("DB_USER"),
            password=os.getenv("DB_PASSWORD"),
            dsn=os.getenv("DB_DSN"),
        ) as connection:
            print("数据库连接成功！")
            print(f"数据库版本：{connection.version}")

            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT USER,
                           SYS_CONTEXT('USERENV', 'SERVICE_NAME')
                    FROM dual
                    """
                )
                username, service_name = cursor.fetchone()

                print(f"当前用户：{username}")
                print(f"当前服务：{service_name}")

                cursor.execute(
                    """
                    SELECT table_name
                    FROM user_tables
                    WHERE table_name IN ('PM_AREA', 'PM_UNIT')
                    ORDER BY table_name
                    """
                )
                tables = [row[0] for row in cursor.fetchall()]
                print(
                    "业务表："
                    + (", ".join(tables) if tables else "未找到")
                )

                cursor.execute(
                    """
                    SELECT trigger_name, status
                    FROM user_triggers
                    WHERE trigger_name = 'PM_UNIT_TR_NEW'
                    """
                )
                trigger = cursor.fetchone()

                if trigger:
                    print(f"触发器：{trigger[0]}，状态：{trigger[1]}")
                else:
                    print("触发器：未找到 PM_UNIT_TR_NEW")

    except oracledb.Error as error:
        print("数据库连接或查询失败：")
        print(error)
        sys.exit(1)


if __name__ == "__main__":
    main()