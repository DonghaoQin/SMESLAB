"""Create the core SMESLAB tables required by the web application.

The script is idempotent and only creates missing objects.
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
    print(f"已创建序列：{sequence_name}")


def ensure_table(cursor, table_name, ddl):
    if object_exists(cursor, "TABLE", table_name):
        print(f"保留现有表：{table_name}")
        return
    cursor.execute(ddl)
    print(f"已创建表：{table_name}")


def main():
    with get_connection() as connection:
        with connection.cursor() as cursor:
            ensure_table(
                cursor,
                "PM_AREA",
                """
                CREATE TABLE PM_AREA (
                    AREA_ID    NUMBER PRIMARY KEY,
                    AREA_CODE  VARCHAR2(50) NOT NULL UNIQUE,
                    AREA_NAME  VARCHAR2(100) NOT NULL UNIQUE,
                    STATUS     NUMBER DEFAULT 1 NOT NULL,
                    CREATE_TIME DATE DEFAULT SYSDATE NOT NULL,
                    CONSTRAINT CK_AREA_STATUS CHECK (STATUS IN (0, 1))
                )
                """,
            )
            ensure_sequence(cursor, "PM_AREA_SEQ", "PM_AREA", "AREA_ID")

            ensure_table(
                cursor,
                "PM_UNIT",
                """
                CREATE TABLE PM_UNIT (
                    UNIT_ID    NUMBER PRIMARY KEY,
                    UNIT_CODE  VARCHAR2(50) NOT NULL UNIQUE,
                    UNIT_NAME  VARCHAR2(100) NOT NULL,
                    AREA_NAME  VARCHAR2(100) NOT NULL,
                    STATUS     NUMBER DEFAULT 1 NOT NULL,
                    CREATE_TIME DATE DEFAULT SYSDATE NOT NULL,
                    CONSTRAINT CK_UNIT_STATUS CHECK (STATUS IN (0, 1))
                )
                """,
            )
            ensure_sequence(cursor, "PM_UNIT_SEQ", "PM_UNIT", "UNIT_ID")

            ensure_table(
                cursor,
                "PM_MEASURE_POINT",
                """
                CREATE TABLE PM_MEASURE_POINT (
                    POINT_ID   NUMBER PRIMARY KEY,
                    POINT_CODE VARCHAR2(50) NOT NULL UNIQUE,
                    POINT_NAME VARCHAR2(100) NOT NULL,
                    UNIT_ID    NUMBER NOT NULL,
                    TAG_NAME   VARCHAR2(100),
                    DATA_UNIT  VARCHAR2(20),
                    STATUS     NUMBER DEFAULT 1 NOT NULL,
                    CREATE_TIME DATE DEFAULT SYSDATE NOT NULL,
                    CONSTRAINT FK_POINT_UNIT
                        FOREIGN KEY (UNIT_ID) REFERENCES PM_UNIT (UNIT_ID),
                    CONSTRAINT CK_POINT_STATUS CHECK (STATUS IN (0, 1))
                )
                """,
            )
            ensure_sequence(
                cursor,
                "PM_MEASURE_POINT_SEQ",
                "PM_MEASURE_POINT",
                "POINT_ID",
            )

            ensure_table(
                cursor,
                "PM_POINT_DATA",
                """
                CREATE TABLE PM_POINT_DATA (
                    DATA_ID     NUMBER PRIMARY KEY,
                    POINT_ID    NUMBER NOT NULL,
                    DATA_TIME   DATE NOT NULL,
                    DATA_VALUE  NUMBER NOT NULL,
                    DATA_STATUS NUMBER DEFAULT 1 NOT NULL,
                    CREATE_TIME DATE DEFAULT SYSDATE NOT NULL,
                    CONSTRAINT FK_DATA_POINT
                        FOREIGN KEY (POINT_ID)
                        REFERENCES PM_MEASURE_POINT (POINT_ID),
                    CONSTRAINT CK_DATA_STATUS CHECK (DATA_STATUS IN (0, 1))
                )
                """,
            )
            ensure_sequence(cursor, "PM_POINT_DATA_SEQ", "PM_POINT_DATA", "DATA_ID")

            cursor.execute(
                """
                CREATE OR REPLACE TRIGGER PM_UNIT_TR_NEW
                BEFORE INSERT OR UPDATE OF AREA_NAME ON PM_UNIT
                FOR EACH ROW
                DECLARE
                    area_id PM_AREA.AREA_ID%TYPE;
                BEGIN
                    SELECT AREA_ID
                      INTO area_id
                      FROM PM_AREA
                     WHERE AREA_NAME = :NEW.AREA_NAME
                       AND STATUS = 1;
                END;
                """
            )
            print("已创建或更新触发器：PM_UNIT_TR_NEW")

        connection.commit()

    print("第一阶段基础数据库对象准备完成。")


if __name__ == "__main__":
    main()
