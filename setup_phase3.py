"""Create the inbound/outbound metering model without touching existing data."""

from dotenv import load_dotenv

from db import get_connection
from setup_phase2 import ensure_sequence, object_exists


load_dotenv(".env")


def main():
    with get_connection() as connection:
        with connection.cursor() as cursor:
            if not object_exists(cursor, "TABLE", "PM_INOUT_POINT"):
                cursor.execute(
                    """
                    CREATE TABLE PM_INOUT_POINT (
                        INOUT_ID       NUMBER PRIMARY KEY,
                        INOUT_CODE     VARCHAR2(50) NOT NULL UNIQUE,
                        INOUT_NAME     VARCHAR2(100) NOT NULL,
                        AREA_ID        NUMBER NOT NULL,
                        DIRECTION      VARCHAR2(10) NOT NULL,
                        MATERIAL_NAME  VARCHAR2(100),
                        STATUS         NUMBER DEFAULT 1 NOT NULL,
                        CREATE_TIME    DATE DEFAULT SYSDATE NOT NULL,
                        CONSTRAINT FK_INOUT_AREA
                            FOREIGN KEY (AREA_ID) REFERENCES PM_AREA (AREA_ID),
                        CONSTRAINT CK_INOUT_DIRECTION
                            CHECK (DIRECTION IN ('IN', 'OUT')),
                        CONSTRAINT CK_INOUT_STATUS
                            CHECK (STATUS IN (0, 1))
                    )
                    """
                )
                print("已创建表：PM_INOUT_POINT")
            else:
                print("保留现有表：PM_INOUT_POINT")

            ensure_sequence(
                cursor,
                "PM_INOUT_POINT_SEQ",
                "PM_INOUT_POINT",
                "INOUT_ID",
            )

            if not object_exists(cursor, "TABLE", "PM_INOUT_METER_REL"):
                cursor.execute(
                    """
                    CREATE TABLE PM_INOUT_METER_REL (
                        REL_ID          NUMBER PRIMARY KEY,
                        INOUT_ID        NUMBER NOT NULL,
                        POINT_ID        NUMBER NOT NULL,
                        EFFECTIVE_FROM  DATE NOT NULL,
                        EFFECTIVE_TO    DATE,
                        METER_ORDER     NUMBER DEFAULT 1 NOT NULL,
                        STATUS          NUMBER DEFAULT 1 NOT NULL,
                        CREATE_TIME     DATE DEFAULT SYSDATE NOT NULL,
                        CONSTRAINT FK_REL_INOUT
                            FOREIGN KEY (INOUT_ID)
                            REFERENCES PM_INOUT_POINT (INOUT_ID),
                        CONSTRAINT FK_REL_MEASURE_POINT
                            FOREIGN KEY (POINT_ID)
                            REFERENCES PM_MEASURE_POINT (POINT_ID),
                        CONSTRAINT CK_REL_PERIOD
                            CHECK (
                                EFFECTIVE_TO IS NULL
                                OR EFFECTIVE_TO > EFFECTIVE_FROM
                            ),
                        CONSTRAINT CK_REL_STATUS
                            CHECK (STATUS IN (0, 1)),
                        CONSTRAINT UQ_REL_START
                            UNIQUE (INOUT_ID, POINT_ID, EFFECTIVE_FROM)
                    )
                    """
                )
                print("已创建表：PM_INOUT_METER_REL")
            else:
                print("保留现有表：PM_INOUT_METER_REL")

            ensure_sequence(
                cursor,
                "PM_INOUT_METER_REL_SEQ",
                "PM_INOUT_METER_REL",
                "REL_ID",
            )

            if not object_exists(cursor, "TABLE", "PM_SHIFT"):
                cursor.execute(
                    """
                    CREATE TABLE PM_SHIFT (
                        SHIFT_ID      NUMBER PRIMARY KEY,
                        SHIFT_CODE    VARCHAR2(50) NOT NULL UNIQUE,
                        SHIFT_NAME    VARCHAR2(50) NOT NULL,
                        START_TIME    DATE NOT NULL,
                        END_TIME      DATE NOT NULL,
                        STATUS        NUMBER DEFAULT 1 NOT NULL,
                        CREATE_TIME   DATE DEFAULT SYSDATE NOT NULL,
                        CONSTRAINT CK_SHIFT_PERIOD
                            CHECK (END_TIME > START_TIME),
                        CONSTRAINT CK_SHIFT_STATUS
                            CHECK (STATUS IN (0, 1))
                    )
                    """
                )
                print("已创建表：PM_SHIFT")
            else:
                print("保留现有表：PM_SHIFT")

            ensure_sequence(
                cursor,
                "PM_SHIFT_SEQ",
                "PM_SHIFT",
                "SHIFT_ID",
            )

            if not object_exists(cursor, "TABLE", "PM_SHIFT_READING"):
                cursor.execute(
                    """
                    CREATE TABLE PM_SHIFT_READING (
                        READING_ID        NUMBER PRIMARY KEY,
                        SHIFT_ID          NUMBER NOT NULL,
                        REL_ID            NUMBER NOT NULL,
                        PREVIOUS_READING  NUMBER NOT NULL,
                        END_READING       NUMBER NOT NULL,
                        SHIFT_QUANTITY    NUMBER NOT NULL,
                        DATA_STATUS       NUMBER DEFAULT 1 NOT NULL,
                        CREATE_USER       VARCHAR2(50),
                        CREATE_TIME       DATE DEFAULT SYSDATE NOT NULL,
                        UPDATE_TIME       DATE,
                        CONSTRAINT FK_READING_SHIFT
                            FOREIGN KEY (SHIFT_ID) REFERENCES PM_SHIFT (SHIFT_ID),
                        CONSTRAINT FK_READING_REL
                            FOREIGN KEY (REL_ID)
                            REFERENCES PM_INOUT_METER_REL (REL_ID),
                        CONSTRAINT CK_READING_STATUS
                            CHECK (DATA_STATUS IN (0, 1)),
                        CONSTRAINT UQ_SHIFT_REL
                            UNIQUE (SHIFT_ID, REL_ID)
                    )
                    """
                )
                print("已创建表：PM_SHIFT_READING")
            else:
                print("保留现有表：PM_SHIFT_READING")

            ensure_sequence(
                cursor,
                "PM_SHIFT_READING_SEQ",
                "PM_SHIFT_READING",
                "READING_ID",
            )

        connection.commit()

    print("第三阶段数据库对象准备完成。")


if __name__ == "__main__":
    main()
