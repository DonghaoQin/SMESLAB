"""Create the material-flow and reporting tables for the MES simulation.

The script is idempotent. Existing objects and business data are preserved.
"""

from dotenv import load_dotenv

from db import get_connection
from setup_phase2 import ensure_sequence, object_exists


load_dotenv(".env")


def ensure_index(cursor, index_name, ddl):
    if object_exists(cursor, "INDEX", index_name):
        print(f"保留现有索引：{index_name}")
        return
    cursor.execute(ddl)
    print(f"已创建索引：{index_name}")


def main():
    with get_connection() as connection:
        with connection.cursor() as cursor:
            if not object_exists(cursor, "TABLE", "PM_MATERIAL"):
                cursor.execute(
                    """
                    CREATE TABLE PM_MATERIAL (
                        MATERIAL_ID       NUMBER PRIMARY KEY,
                        MATERIAL_CODE     VARCHAR2(50) NOT NULL UNIQUE,
                        MATERIAL_NAME     VARCHAR2(100) NOT NULL,
                        MATERIAL_CATEGORY VARCHAR2(50),
                        BASE_UNIT         VARCHAR2(20) NOT NULL,
                        STATUS            NUMBER DEFAULT 1 NOT NULL,
                        CREATE_TIME       DATE DEFAULT SYSDATE NOT NULL,
                        CONSTRAINT CK_MATERIAL_STATUS
                            CHECK (STATUS IN (0, 1))
                    )
                    """
                )
                print("已创建表：PM_MATERIAL")
            else:
                print("保留现有表：PM_MATERIAL")
            ensure_sequence(
                cursor, "PM_MATERIAL_SEQ", "PM_MATERIAL", "MATERIAL_ID"
            )

            if not object_exists(cursor, "TABLE", "PM_LINE"):
                cursor.execute(
                    """
                    CREATE TABLE PM_LINE (
                        LINE_ID       NUMBER PRIMARY KEY,
                        LINE_CODE     VARCHAR2(50) NOT NULL UNIQUE,
                        LINE_NAME     VARCHAR2(100) NOT NULL,
                        UNIT_ID       NUMBER NOT NULL,
                        MATERIAL_ID   NUMBER,
                        DIRECTION     VARCHAR2(10) DEFAULT 'BOTH' NOT NULL,
                        STATUS        NUMBER DEFAULT 1 NOT NULL,
                        CREATE_TIME   DATE DEFAULT SYSDATE NOT NULL,
                        CONSTRAINT FK_LINE_UNIT
                            FOREIGN KEY (UNIT_ID) REFERENCES PM_UNIT (UNIT_ID),
                        CONSTRAINT FK_LINE_MATERIAL
                            FOREIGN KEY (MATERIAL_ID)
                            REFERENCES PM_MATERIAL (MATERIAL_ID),
                        CONSTRAINT CK_LINE_DIRECTION
                            CHECK (DIRECTION IN ('IN', 'OUT', 'BOTH')),
                        CONSTRAINT CK_LINE_STATUS
                            CHECK (STATUS IN (0, 1))
                    )
                    """
                )
                print("已创建表：PM_LINE")
            else:
                print("保留现有表：PM_LINE")
            ensure_sequence(cursor, "PM_LINE_SEQ", "PM_LINE", "LINE_ID")
            ensure_index(
                cursor,
                "IX_LINE_UNIT",
                "CREATE INDEX IX_LINE_UNIT ON PM_LINE (UNIT_ID)",
            )

            if not object_exists(cursor, "TABLE", "PM_TANK"):
                cursor.execute(
                    """
                    CREATE TABLE PM_TANK (
                        TANK_ID       NUMBER PRIMARY KEY,
                        TANK_CODE     VARCHAR2(50) NOT NULL UNIQUE,
                        TANK_NAME     VARCHAR2(100) NOT NULL,
                        AREA_ID       NUMBER NOT NULL,
                        MATERIAL_ID   NUMBER,
                        CAPACITY      NUMBER,
                        DATA_UNIT     VARCHAR2(20),
                        STATUS        NUMBER DEFAULT 1 NOT NULL,
                        CREATE_TIME   DATE DEFAULT SYSDATE NOT NULL,
                        CONSTRAINT FK_TANK_AREA
                            FOREIGN KEY (AREA_ID) REFERENCES PM_AREA (AREA_ID),
                        CONSTRAINT FK_TANK_MATERIAL
                            FOREIGN KEY (MATERIAL_ID)
                            REFERENCES PM_MATERIAL (MATERIAL_ID),
                        CONSTRAINT CK_TANK_CAPACITY
                            CHECK (CAPACITY IS NULL OR CAPACITY > 0),
                        CONSTRAINT CK_TANK_STATUS
                            CHECK (STATUS IN (0, 1))
                    )
                    """
                )
                print("已创建表：PM_TANK")
            else:
                print("保留现有表：PM_TANK")
            ensure_sequence(cursor, "PM_TANK_SEQ", "PM_TANK", "TANK_ID")
            ensure_index(
                cursor,
                "IX_TANK_AREA",
                "CREATE INDEX IX_TANK_AREA ON PM_TANK (AREA_ID)",
            )

            if not object_exists(cursor, "TABLE", "PM_BUSINESS_RELATION"):
                cursor.execute(
                    """
                    CREATE TABLE PM_BUSINESS_RELATION (
                        RELATION_ID       NUMBER PRIMARY KEY,
                        RELATION_CODE     VARCHAR2(50) NOT NULL UNIQUE,
                        RELATION_NAME     VARCHAR2(100) NOT NULL,
                        BUSINESS_TYPE     VARCHAR2(20) NOT NULL,
                        MATERIAL_ID       NUMBER NOT NULL,
                        SOURCE_KIND       VARCHAR2(20) NOT NULL,
                        SOURCE_INOUT_ID   NUMBER,
                        SOURCE_UNIT_ID    NUMBER,
                        SOURCE_TANK_ID    NUMBER,
                        SOURCE_LINE_ID    NUMBER,
                        TARGET_KIND       VARCHAR2(20) NOT NULL,
                        TARGET_INOUT_ID   NUMBER,
                        TARGET_UNIT_ID    NUMBER,
                        TARGET_TANK_ID    NUMBER,
                        TARGET_LINE_ID    NUMBER,
                        EFFECTIVE_FROM    DATE NOT NULL,
                        EFFECTIVE_TO      DATE,
                        STATUS            NUMBER DEFAULT 1 NOT NULL,
                        CREATE_TIME       DATE DEFAULT SYSDATE NOT NULL,
                        CONSTRAINT FK_BUS_REL_MATERIAL
                            FOREIGN KEY (MATERIAL_ID)
                            REFERENCES PM_MATERIAL (MATERIAL_ID),
                        CONSTRAINT FK_BUS_SRC_INOUT
                            FOREIGN KEY (SOURCE_INOUT_ID)
                            REFERENCES PM_INOUT_POINT (INOUT_ID),
                        CONSTRAINT FK_BUS_SRC_UNIT
                            FOREIGN KEY (SOURCE_UNIT_ID)
                            REFERENCES PM_UNIT (UNIT_ID),
                        CONSTRAINT FK_BUS_SRC_TANK
                            FOREIGN KEY (SOURCE_TANK_ID)
                            REFERENCES PM_TANK (TANK_ID),
                        CONSTRAINT FK_BUS_SRC_LINE
                            FOREIGN KEY (SOURCE_LINE_ID)
                            REFERENCES PM_LINE (LINE_ID),
                        CONSTRAINT FK_BUS_TGT_INOUT
                            FOREIGN KEY (TARGET_INOUT_ID)
                            REFERENCES PM_INOUT_POINT (INOUT_ID),
                        CONSTRAINT FK_BUS_TGT_UNIT
                            FOREIGN KEY (TARGET_UNIT_ID)
                            REFERENCES PM_UNIT (UNIT_ID),
                        CONSTRAINT FK_BUS_TGT_TANK
                            FOREIGN KEY (TARGET_TANK_ID)
                            REFERENCES PM_TANK (TANK_ID),
                        CONSTRAINT FK_BUS_TGT_LINE
                            FOREIGN KEY (TARGET_LINE_ID)
                            REFERENCES PM_LINE (LINE_ID),
                        CONSTRAINT CK_BUS_REL_TYPE
                            CHECK (BUSINESS_TYPE IN ('RECEIPT', 'PAYMENT', 'MUTUAL')),
                        CONSTRAINT CK_BUS_REL_PERIOD
                            CHECK (
                                EFFECTIVE_TO IS NULL
                                OR EFFECTIVE_TO > EFFECTIVE_FROM
                            ),
                        CONSTRAINT CK_BUS_REL_STATUS
                            CHECK (STATUS IN (0, 1)),
                        CONSTRAINT CK_BUS_SOURCE_KIND CHECK (
                            (SOURCE_KIND = 'INOUT_POINT'
                             AND SOURCE_INOUT_ID IS NOT NULL
                             AND SOURCE_UNIT_ID IS NULL
                             AND SOURCE_TANK_ID IS NULL
                             AND SOURCE_LINE_ID IS NULL)
                            OR
                            (SOURCE_KIND = 'UNIT'
                             AND SOURCE_INOUT_ID IS NULL
                             AND SOURCE_UNIT_ID IS NOT NULL
                             AND SOURCE_TANK_ID IS NULL
                             AND SOURCE_LINE_ID IS NULL)
                            OR
                            (SOURCE_KIND = 'TANK'
                             AND SOURCE_INOUT_ID IS NULL
                             AND SOURCE_UNIT_ID IS NULL
                             AND SOURCE_TANK_ID IS NOT NULL
                             AND SOURCE_LINE_ID IS NULL)
                            OR
                            (SOURCE_KIND = 'LINE'
                             AND SOURCE_INOUT_ID IS NULL
                             AND SOURCE_UNIT_ID IS NULL
                             AND SOURCE_TANK_ID IS NULL
                             AND SOURCE_LINE_ID IS NOT NULL)
                        ),
                        CONSTRAINT CK_BUS_TARGET_KIND CHECK (
                            (TARGET_KIND = 'INOUT_POINT'
                             AND TARGET_INOUT_ID IS NOT NULL
                             AND TARGET_UNIT_ID IS NULL
                             AND TARGET_TANK_ID IS NULL
                             AND TARGET_LINE_ID IS NULL)
                            OR
                            (TARGET_KIND = 'UNIT'
                             AND TARGET_INOUT_ID IS NULL
                             AND TARGET_UNIT_ID IS NOT NULL
                             AND TARGET_TANK_ID IS NULL
                             AND TARGET_LINE_ID IS NULL)
                            OR
                            (TARGET_KIND = 'TANK'
                             AND TARGET_INOUT_ID IS NULL
                             AND TARGET_UNIT_ID IS NULL
                             AND TARGET_TANK_ID IS NOT NULL
                             AND TARGET_LINE_ID IS NULL)
                            OR
                            (TARGET_KIND = 'LINE'
                             AND TARGET_INOUT_ID IS NULL
                             AND TARGET_UNIT_ID IS NULL
                             AND TARGET_TANK_ID IS NULL
                             AND TARGET_LINE_ID IS NOT NULL)
                        )
                    )
                    """
                )
                print("已创建表：PM_BUSINESS_RELATION")
            else:
                print("保留现有表：PM_BUSINESS_RELATION")
            ensure_sequence(
                cursor,
                "PM_BUSINESS_RELATION_SEQ",
                "PM_BUSINESS_RELATION",
                "RELATION_ID",
            )
            ensure_index(
                cursor,
                "IX_BUS_REL_MATERIAL",
                "CREATE INDEX IX_BUS_REL_MATERIAL "
                "ON PM_BUSINESS_RELATION (MATERIAL_ID)",
            )

            if not object_exists(cursor, "TABLE", "PM_DAILY_BALANCE"):
                cursor.execute(
                    """
                    CREATE TABLE PM_DAILY_BALANCE (
                        BALANCE_ID       NUMBER PRIMARY KEY,
                        BALANCE_DATE     DATE NOT NULL,
                        AREA_ID          NUMBER NOT NULL,
                        MATERIAL_ID      NUMBER NOT NULL,
                        IN_QUANTITY      NUMBER DEFAULT 0 NOT NULL,
                        OUT_QUANTITY     NUMBER DEFAULT 0 NOT NULL,
                        STOCK_CHANGE     NUMBER DEFAULT 0 NOT NULL,
                        DIFFERENCE_QTY   NUMBER DEFAULT 0 NOT NULL,
                        STATUS           NUMBER DEFAULT 0 NOT NULL,
                        CREATE_USER      VARCHAR2(50),
                        CREATE_TIME      DATE DEFAULT SYSDATE NOT NULL,
                        UPDATE_TIME      DATE,
                        CONSTRAINT FK_DAILY_AREA
                            FOREIGN KEY (AREA_ID) REFERENCES PM_AREA (AREA_ID),
                        CONSTRAINT FK_DAILY_MATERIAL
                            FOREIGN KEY (MATERIAL_ID)
                            REFERENCES PM_MATERIAL (MATERIAL_ID),
                        CONSTRAINT UQ_DAILY_BALANCE
                            UNIQUE (BALANCE_DATE, AREA_ID, MATERIAL_ID),
                        CONSTRAINT CK_DAILY_DATE
                            CHECK (BALANCE_DATE = TRUNC(BALANCE_DATE)),
                        CONSTRAINT CK_DAILY_STATUS
                            CHECK (STATUS IN (0, 1, 2))
                    )
                    """
                )
                print("已创建表：PM_DAILY_BALANCE")
            else:
                print("保留现有表：PM_DAILY_BALANCE")
            ensure_sequence(
                cursor,
                "PM_DAILY_BALANCE_SEQ",
                "PM_DAILY_BALANCE",
                "BALANCE_ID",
            )
            ensure_index(
                cursor,
                "IX_DAILY_DATE_AREA",
                "CREATE INDEX IX_DAILY_DATE_AREA "
                "ON PM_DAILY_BALANCE (BALANCE_DATE, AREA_ID)",
            )

            if not object_exists(cursor, "TABLE", "PM_MONTHLY_REPORT"):
                cursor.execute(
                    """
                    CREATE TABLE PM_MONTHLY_REPORT (
                        REPORT_ID         NUMBER PRIMARY KEY,
                        MONTH_START       DATE NOT NULL,
                        AREA_ID           NUMBER NOT NULL,
                        MATERIAL_ID       NUMBER NOT NULL,
                        TOTAL_IN_QTY      NUMBER DEFAULT 0 NOT NULL,
                        TOTAL_OUT_QTY     NUMBER DEFAULT 0 NOT NULL,
                        STOCK_CHANGE      NUMBER DEFAULT 0 NOT NULL,
                        DIFFERENCE_QTY    NUMBER DEFAULT 0 NOT NULL,
                        STATUS            NUMBER DEFAULT 0 NOT NULL,
                        GENERATE_USER     VARCHAR2(50),
                        GENERATE_TIME     DATE DEFAULT SYSDATE NOT NULL,
                        CONSTRAINT FK_MONTH_AREA
                            FOREIGN KEY (AREA_ID) REFERENCES PM_AREA (AREA_ID),
                        CONSTRAINT FK_MONTH_MATERIAL
                            FOREIGN KEY (MATERIAL_ID)
                            REFERENCES PM_MATERIAL (MATERIAL_ID),
                        CONSTRAINT UQ_MONTH_REPORT
                            UNIQUE (MONTH_START, AREA_ID, MATERIAL_ID),
                        CONSTRAINT CK_MONTH_START
                            CHECK (MONTH_START = TRUNC(MONTH_START, 'MM')),
                        CONSTRAINT CK_MONTH_STATUS
                            CHECK (STATUS IN (0, 1, 2))
                    )
                    """
                )
                print("已创建表：PM_MONTHLY_REPORT")
            else:
                print("保留现有表：PM_MONTHLY_REPORT")
            ensure_sequence(
                cursor,
                "PM_MONTHLY_REPORT_SEQ",
                "PM_MONTHLY_REPORT",
                "REPORT_ID",
            )
            ensure_index(
                cursor,
                "IX_MONTH_AREA",
                "CREATE INDEX IX_MONTH_AREA "
                "ON PM_MONTHLY_REPORT (MONTH_START, AREA_ID)",
            )

        connection.commit()

    print("第四阶段 MES 业务表准备完成。")


if __name__ == "__main__":
    main()
