"""Add repeatable warning and exception records for dashboard testing."""

from datetime import datetime, timedelta
import random

from dotenv import load_dotenv

from db import get_connection

load_dotenv(".env")

WARNING_POINTS = [
    ("QWARN_01", "质量演示预警测点01", "QWARN01.SIM.PV", "℃"),
    ("QWARN_02", "质量演示预警测点02", "QWARN02.SIM.PV", "t/h"),
    ("QWARN_03", "质量演示预警测点03", "QWARN03.SIM.PV", "MPa"),
    ("QWARN_04", "质量演示预警测点04", "QWARN04.SIM.PV", "%"),
    ("QWARN_05", "质量演示预警测点05", "QWARN05.SIM.PV", "℃"),
    ("QWARN_06", "质量演示预警测点06", "QWARN06.SIM.PV", "t/h"),
    ("QWARN_07", "质量演示预警测点07", "QWARN07.SIM.PV", "MPa"),
    ("QWARN_08", "质量演示预警测点08", "QWARN08.SIM.PV", "%"),
    ("QWARN_09", "质量演示预警测点09", "QWARN09.SIM.PV", "℃"),
    ("QWARN_10", "质量演示预警测点10", "QWARN10.SIM.PV", "t/h"),
]


def fetch_id(cursor, table, id_column, code_column, code):
    cursor.execute(
        f"SELECT {id_column} FROM {table} WHERE {code_column}=:code",
        {"code": code},
    )
    row = cursor.fetchone()
    return int(row[0]) if row else None


def main():
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT UNIT_ID
                FROM PM_UNIT
                WHERE STATUS=1
                ORDER BY UNIT_ID
                """)
            unit_ids = [int(row[0]) for row in cursor]
            if not unit_ids:
                raise RuntimeError("没有可用的启用装置，无法创建预警测点。")

            rng = random.Random()
            for index, (code, name, tag, data_unit) in enumerate(WARNING_POINTS):
                unit_id = rng.choice(unit_ids)
                cursor.execute(
                    """
                    MERGE INTO PM_MEASURE_POINT T
                    USING (SELECT :code POINT_CODE FROM DUAL) S
                    ON (T.POINT_CODE=S.POINT_CODE)
                    WHEN MATCHED THEN UPDATE SET
                        T.POINT_NAME=:name, T.UNIT_ID=:unit_id,
                        T.TAG_NAME=:tag, T.DATA_UNIT=:data_unit, T.STATUS=1
                    WHEN NOT MATCHED THEN INSERT (
                        POINT_ID, POINT_CODE, POINT_NAME, UNIT_ID,
                        TAG_NAME, DATA_UNIT, STATUS, CREATE_TIME
                    ) VALUES (
                        PM_MEASURE_POINT_SEQ.NEXTVAL, :code, :name, :unit_id,
                        :tag, :data_unit, 1, SYSDATE
                    )
                    """,
                    {
                        "code": code,
                        "name": name,
                        "unit_id": unit_id,
                        "tag": tag,
                        "data_unit": data_unit,
                    },
                )

            cursor.execute("""
                SELECT POINT_ID
                FROM PM_MEASURE_POINT
                WHERE STATUS=1
                  AND POINT_CODE NOT LIKE 'QWARN_%'
                ORDER BY DBMS_RANDOM.VALUE
                FETCH FIRST 3 ROWS ONLY
                """)
            exception_point_ids = [int(row[0]) for row in cursor]
            if len(exception_point_ids) < 3:
                raise RuntimeError("可用于创建异常数据的测量点少于 3 个。")

            for index, point_id in enumerate(exception_point_ids, start=1):
                data_time = datetime.now().replace(second=0, microsecond=0)
                data_time -= timedelta(minutes=index)
                cursor.execute(
                    """
                    INSERT INTO PM_POINT_DATA (
                        DATA_ID, POINT_ID, DATA_TIME, DATA_VALUE,
                        DATA_STATUS, CREATE_TIME
                    ) VALUES (
                        PM_POINT_DATA_SEQ.NEXTVAL, :point_id, :data_time,
                        :data_value, 0, SYSDATE
                    )
                    """,
                    {
                        "point_id": point_id,
                        "data_time": data_time,
                        "data_value": round(100 + index * 7.35, 3),
                    },
                )

        connection.commit()

    print("已写入质量演示数据：10 个预警测点，3 条异常采集记录。")


if __name__ == "__main__":
    main()
