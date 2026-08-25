"""Prepare the existing SMESLAB schema for the phase-2 web modules.

The script is intentionally idempotent: it only creates objects that are
missing and never removes or rewrites existing business data.
"""

from dotenv import load_dotenv

from db import get_connection


load_dotenv(".env")


def object_exists(cursor, object_type, object_name):
    cursor.execute(
        """
        SELECT COUNT(*)
        FROM USER_OBJECTS
        WHERE OBJECT_TYPE = :object_type
          AND OBJECT_NAME = :object_name
        """,
        {
            "object_type": object_type.upper(),
            "object_name": object_name.upper(),
        },
    )
    return cursor.fetchone()[0] > 0


def ensure_sequence(cursor, sequence_name, table_name, id_column):
    if object_exists(cursor, "SEQUENCE", sequence_name):
        print(f"保留现有序列：{sequence_name}")
        return

    cursor.execute(
        f"SELECT NVL(MAX({id_column}), 0) + 1 FROM {table_name}"
    )
    start_with = int(cursor.fetchone()[0])
    cursor.execute(
        f"""
        CREATE SEQUENCE {sequence_name}
        START WITH {start_with}
        INCREMENT BY 1
        NOCACHE
        NOCYCLE
        """
    )
    print(f"已创建序列：{sequence_name}（起始值 {start_with}）")


def main():
    with get_connection() as connection:
        with connection.cursor() as cursor:
            ensure_sequence(
                cursor,
                "PM_MEASURE_POINT_SEQ",
                "PM_MEASURE_POINT",
                "POINT_ID",
            )
            ensure_sequence(
                cursor,
                "PM_POINT_DATA_SEQ",
                "PM_POINT_DATA",
                "DATA_ID",
            )

            if not object_exists(cursor, "TABLE", "APP_OPERATION_LOG"):
                cursor.execute(
                    """
                    CREATE TABLE APP_OPERATION_LOG (
                        LOG_ID          NUMBER PRIMARY KEY,
                        USERNAME        VARCHAR2(50) NOT NULL,
                        MODULE_NAME     VARCHAR2(50) NOT NULL,
                        ACTION_NAME     VARCHAR2(30) NOT NULL,
                        BUSINESS_KEY    VARCHAR2(100),
                        DETAIL_TEXT     VARCHAR2(1000),
                        RESULT_STATUS   VARCHAR2(20) NOT NULL,
                        ERROR_MESSAGE   VARCHAR2(2000),
                        CREATE_TIME     DATE DEFAULT SYSDATE NOT NULL
                    )
                    """
                )
                print("已创建表：APP_OPERATION_LOG")
            else:
                print("保留现有表：APP_OPERATION_LOG")

            ensure_sequence(
                cursor,
                "APP_OPERATION_LOG_SEQ",
                "APP_OPERATION_LOG",
                "LOG_ID",
            )

        connection.commit()

    print("第二阶段数据库对象准备完成。")


if __name__ == "__main__":
    main()
