import os
from datetime import datetime
from decimal import Decimal, InvalidOperation
from functools import wraps
from hmac import compare_digest

import oracledb
from dotenv import load_dotenv
from flask import (
    Flask,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from db import get_connection

load_dotenv()

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv(
    "FLASK_SECRET_KEY",
    "smeslab-local-development-key",
)
app.config["APP_USERNAME"] = os.getenv("APP_USERNAME", "admin")
app.config["APP_PASSWORD"] = os.getenv("APP_PASSWORD", "123456")


def login_required(view_function):
    @wraps(view_function)
    def wrapped_view(*args, **kwargs):
        if "username" not in session:
            return redirect(url_for("login"))
        return view_function(*args, **kwargs)

    return wrapped_view


def oracle_error_text(error):
    if error.args:
        error_object = error.args[0]
        message = getattr(error_object, "message", None)
        if message:
            return message.strip()
    return str(error).strip()


def get_area_options():
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT AREA_ID, AREA_CODE, AREA_NAME
                FROM PM_AREA
                WHERE STATUS = 1
                ORDER BY AREA_CODE
                """)
            return [
                {
                    "area_id": row[0],
                    "area_code": row[1],
                    "area_name": row[2],
                }
                for row in cursor
            ]


def get_unit_options(enabled_only=True):
    where_clause = "WHERE STATUS = 1" if enabled_only else ""
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(f"""
                SELECT UNIT_ID, UNIT_CODE, UNIT_NAME, AREA_NAME, STATUS
                FROM PM_UNIT
                {where_clause}
                ORDER BY UNIT_CODE
                """)
            return [
                {
                    "unit_id": row[0],
                    "unit_code": row[1],
                    "unit_name": row[2],
                    "area_name": row[3],
                    "status": row[4],
                }
                for row in cursor
            ]


def get_point_options(enabled_only=True):
    where_clause = "WHERE P.STATUS = 1" if enabled_only else ""
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(f"""
                SELECT
                    P.POINT_ID,
                    P.POINT_CODE,
                    P.POINT_NAME,
                    P.TAG_NAME,
                    P.DATA_UNIT,
                    P.STATUS,
                    U.UNIT_CODE,
                    U.UNIT_NAME
                FROM PM_MEASURE_POINT P
                JOIN PM_UNIT U ON U.UNIT_ID = P.UNIT_ID
                {where_clause}
                ORDER BY U.UNIT_CODE, P.POINT_CODE
                """)
            return [
                {
                    "point_id": row[0],
                    "point_code": row[1],
                    "point_name": row[2],
                    "tag_name": row[3],
                    "data_unit": row[4],
                    "status": row[5],
                    "unit_code": row[6],
                    "unit_name": row[7],
                }
                for row in cursor
            ]


def get_inout_options(enabled_only=True):
    where_clause = "WHERE I.STATUS = 1" if enabled_only else ""
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(f"""
                SELECT
                    I.INOUT_ID,
                    I.INOUT_CODE,
                    I.INOUT_NAME,
                    I.DIRECTION,
                    I.MATERIAL_NAME,
                    I.STATUS,
                    A.AREA_CODE,
                    A.AREA_NAME
                FROM PM_INOUT_POINT I
                JOIN PM_AREA A ON A.AREA_ID = I.AREA_ID
                {where_clause}
                ORDER BY I.INOUT_CODE
                """)
            return [
                {
                    "inout_id": row[0],
                    "inout_code": row[1],
                    "inout_name": row[2],
                    "direction": row[3],
                    "material_name": row[4],
                    "status": row[5],
                    "area_code": row[6],
                    "area_name": row[7],
                }
                for row in cursor
            ]


def relation_overlap_count(
    cursor,
    inout_id,
    meter_order,
    effective_from,
    effective_to,
    exclude_rel_id=None,
):
    """Count active relations whose half-open periods overlap [from, to)."""
    cursor.execute(
        """
        SELECT COUNT(*)
        FROM PM_INOUT_METER_REL
        WHERE INOUT_ID = :inout_id
          AND METER_ORDER = :meter_order
          AND STATUS = 1
          AND (:exclude_rel_id IS NULL OR REL_ID <> :exclude_rel_id)
          AND (:effective_to IS NULL OR EFFECTIVE_FROM < :effective_to)
          AND (EFFECTIVE_TO IS NULL OR EFFECTIVE_TO > :effective_from)
        """,
        {
            "inout_id": inout_id,
            "meter_order": meter_order,
            "effective_from": effective_from,
            "effective_to": effective_to,
            "exclude_rel_id": exclude_rel_id,
        },
    )
    return cursor.fetchone()[0]


def shift_overlap_count(
    cursor,
    start_time,
    end_time,
    exclude_shift_id=None,
):
    cursor.execute(
        """
        SELECT COUNT(*)
        FROM PM_SHIFT
        WHERE STATUS = 1
          AND (:exclude_shift_id IS NULL OR SHIFT_ID <> :exclude_shift_id)
          AND START_TIME < :end_time
          AND END_TIME > :start_time
        """,
        {
            "start_time": start_time,
            "end_time": end_time,
            "exclude_shift_id": exclude_shift_id,
        },
    )
    return cursor.fetchone()[0]


def parse_local_datetime(value):
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M")
    except (TypeError, ValueError):
        return None


def record_operation(
    module_name,
    action_name,
    business_key=None,
    detail_text=None,
    result_status="SUCCESS",
    error_message=None,
):
    """Write an audit row without allowing logging to break business work."""
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO APP_OPERATION_LOG (
                        LOG_ID,
                        USERNAME,
                        MODULE_NAME,
                        ACTION_NAME,
                        BUSINESS_KEY,
                        DETAIL_TEXT,
                        RESULT_STATUS,
                        ERROR_MESSAGE,
                        CREATE_TIME
                    )
                    VALUES (
                        APP_OPERATION_LOG_SEQ.NEXTVAL,
                        :username,
                        :module_name,
                        :action_name,
                        :business_key,
                        :detail_text,
                        :result_status,
                        :error_message,
                        SYSDATE
                    )
                    """,
                    {
                        "username": session.get("username", "SYSTEM"),
                        "module_name": module_name[:50],
                        "action_name": action_name[:30],
                        "business_key": (
                            str(business_key)[:100]
                            if business_key is not None
                            else None
                        ),
                        "detail_text": (detail_text[:1000] if detail_text else None),
                        "result_status": result_status[:20],
                        "error_message": (
                            error_message[:2000] if error_message else None
                        ),
                    },
                )
            connection.commit()
    except oracledb.Error:
        pass


@app.route("/login", methods=["GET", "POST"])
def login():
    if "username" in session:
        return redirect(url_for("home"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        username_correct = compare_digest(
            username,
            app.config["APP_USERNAME"],
        )
        password_correct = compare_digest(
            password,
            app.config["APP_PASSWORD"],
        )

        if username_correct and password_correct:
            session.clear()
            session["username"] = username
            return redirect(url_for("home"))

        flash("用户名或密码错误，请重新输入。", "error")

    return render_template("login.html")


@app.get("/")
@login_required
def home():
    summary = {
        "area_count": None,
        "unit_count": None,
        "point_count": None,
        "data_count": None,
        "points_without_data": None,
        "inout_count": None,
        "relation_count": None,
        "shift_count": None,
        "trigger_status": "未找到",
        "database_status": "检查中",
        "database_error": None,
        "health_overview": [],
        "quality_alerts": [],
    }

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT COUNT(*) FROM PM_AREA")
                summary["area_count"] = cursor.fetchone()[0]

                cursor.execute("SELECT COUNT(*) FROM PM_UNIT")
                summary["unit_count"] = cursor.fetchone()[0]

                cursor.execute("SELECT COUNT(*) FROM PM_MEASURE_POINT")
                summary["point_count"] = cursor.fetchone()[0]

                cursor.execute("SELECT COUNT(*) FROM PM_POINT_DATA")
                summary["data_count"] = cursor.fetchone()[0]

                cursor.execute("""
                    SELECT COUNT(*)
                    FROM PM_MEASURE_POINT P
                    WHERE NOT EXISTS (
                        SELECT 1
                        FROM PM_POINT_DATA D
                        WHERE D.POINT_ID = P.POINT_ID
                    )
                    """)
                summary["points_without_data"] = cursor.fetchone()[0]

                cursor.execute("SELECT COUNT(*) FROM PM_INOUT_POINT")
                summary["inout_count"] = cursor.fetchone()[0]

                cursor.execute("SELECT COUNT(*) FROM PM_INOUT_METER_REL")
                summary["relation_count"] = cursor.fetchone()[0]

                cursor.execute("SELECT COUNT(*) FROM PM_SHIFT")
                summary["shift_count"] = cursor.fetchone()[0]

                cursor.execute("""
                    SELECT STATUS
                    FROM USER_TRIGGERS
                    WHERE TRIGGER_NAME = 'PM_UNIT_TR_NEW'
                    """)
                trigger = cursor.fetchone()
                if trigger:
                    summary["trigger_status"] = trigger[0]

                cursor.execute("""
                    SELECT
                        COUNT(*),
                        NVL(SUM(CASE WHEN STATUS = 1 THEN 1 ELSE 0 END), 0),
                        NVL(SUM(CASE WHEN STATUS = 0 THEN 1 ELSE 0 END), 0)
                    FROM PM_AREA
                    """)
                area_health = cursor.fetchone()

                cursor.execute("""
                    SELECT
                        COUNT(*),
                        NVL(SUM(CASE WHEN STATUS = 1 THEN 1 ELSE 0 END), 0),
                        NVL(SUM(CASE WHEN STATUS = 0 THEN 1 ELSE 0 END), 0)
                    FROM PM_UNIT
                    """)
                unit_health = cursor.fetchone()

                cursor.execute("""
                    SELECT
                        COUNT(*),
                        NVL(SUM(CASE
                            WHEN P.STATUS = 0 OR EXISTS (
                                SELECT 1 FROM PM_POINT_DATA D
                                WHERE D.POINT_ID = P.POINT_ID
                                  AND D.DATA_STATUS = 0
                            ) THEN 1 ELSE 0 END), 0),
                        NVL(SUM(CASE
                            WHEN P.STATUS = 1 AND NOT EXISTS (
                                SELECT 1 FROM PM_POINT_DATA D
                                WHERE D.POINT_ID = P.POINT_ID
                            ) THEN 1 ELSE 0 END), 0),
                        NVL(SUM(CASE
                            WHEN P.STATUS = 1
                             AND EXISTS (
                                SELECT 1 FROM PM_POINT_DATA D
                                WHERE D.POINT_ID = P.POINT_ID
                            )
                             AND NOT EXISTS (
                                SELECT 1 FROM PM_POINT_DATA D
                                WHERE D.POINT_ID = P.POINT_ID
                                  AND D.DATA_STATUS = 0
                            ) THEN 1 ELSE 0 END), 0)
                    FROM PM_MEASURE_POINT P
                    """)
                point_health = cursor.fetchone()

                cursor.execute("""
                    SELECT
                        COUNT(*),
                        NVL(SUM(CASE WHEN DATA_STATUS = 1 THEN 1 ELSE 0 END), 0),
                        NVL(SUM(CASE WHEN DATA_STATUS = 0 THEN 1 ELSE 0 END), 0)
                    FROM PM_POINT_DATA
                    """)
                data_health = cursor.fetchone()

                cursor.execute("""
                    SELECT
                        COUNT(*),
                        NVL(SUM(CASE
                            WHEN STATUS = 1
                             AND EFFECTIVE_FROM <= SYSDATE
                             AND (EFFECTIVE_TO IS NULL OR EFFECTIVE_TO > SYSDATE)
                            THEN 1 ELSE 0 END), 0),
                        NVL(SUM(CASE
                            WHEN STATUS = 1
                             AND (EFFECTIVE_FROM > SYSDATE OR EFFECTIVE_TO <= SYSDATE)
                            THEN 1 ELSE 0 END), 0),
                        NVL(SUM(CASE WHEN STATUS = 0 THEN 1 ELSE 0 END), 0)
                    FROM PM_INOUT_METER_REL
                    """)
                relation_health = cursor.fetchone()

                cursor.execute("""
                    SELECT
                        COUNT(*),
                        NVL(SUM(CASE WHEN STATUS = 1 THEN 1 ELSE 0 END), 0),
                        NVL(SUM(CASE WHEN STATUS = 0 THEN 1 ELSE 0 END), 0)
                    FROM PM_SHIFT
                    """)
                shift_health = cursor.fetchone()

        summary["health_overview"] = [
            {
                "name": "界区",
                "total": area_health[0],
                "normal": area_health[1],
                "warning": area_health[2],
                "error": 0,
                "note": "启用 / 停用",
            },
            {
                "name": "装置",
                "total": unit_health[0],
                "normal": unit_health[1],
                "warning": unit_health[2],
                "error": 0,
                "note": "启用 / 停用",
            },
            {
                "name": "测量点",
                "total": point_health[0],
                "normal": point_health[3],
                "warning": point_health[2],
                "error": point_health[1],
                "note": "有数据 / 无数据 / 异常",
            },
            {
                "name": "采集记录",
                "total": data_health[0],
                "normal": data_health[1],
                "warning": 0,
                "error": data_health[2],
                "note": "正常 / 异常",
            },
            {
                "name": "计量关系",
                "total": relation_health[0],
                "normal": relation_health[1],
                "warning": relation_health[2],
                "error": relation_health[3],
                "note": "当前有效 / 非当前 / 停用",
            },
            {
                "name": "班次",
                "total": shift_health[0],
                "normal": shift_health[1],
                "warning": shift_health[2],
                "error": 0,
                "note": "启用 / 停用",
            },
        ]
        summary["quality_alerts"] = [
            {
                "level": "warning",
                "label": "预警",
                "title": "测量点暂无采集数据",
                "detail": f"{summary['points_without_data']} 个启用测量点没有采集记录",
                "count": summary["points_without_data"],
                "endpoint": "measure_point_list",
            },
            {
                "level": "error",
                "label": "异常",
                "title": "采集记录状态异常",
                "detail": f"{data_health[2]} 条采集记录被标记为异常",
                "count": data_health[2],
                "endpoint": "point_data_list",
            },
            {
                "level": "warning",
                "label": "预警",
                "title": "班次配置待完善",
                "detail": (
                    "当前没有启用班次" if shift_health[1] == 0 else "班次配置正常"
                ),
                "count": 1 if shift_health[1] == 0 else 0,
                "endpoint": "shift_list",
            },
        ]

        summary["database_status"] = "正常"

    except oracledb.Error as error:
        summary["database_status"] = "异常"
        summary["database_error"] = oracle_error_text(error)
        flash(
            "Oracle 数据暂时无法读取，请检查数据库服务和业务表。",
            "error",
        )

    return render_template(
        "home.html",
        active_page="home",
        summary=summary,
    )


@app.get("/areas")
@login_required
def area_list():
    areas = []

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    SELECT
                        AREA_ID,
                        AREA_CODE,
                        AREA_NAME,
                        STATUS,
                        CREATE_TIME
                    FROM PM_AREA
                    ORDER BY AREA_ID
                    """)
                areas = [
                    {
                        "area_id": row[0],
                        "area_code": row[1],
                        "area_name": row[2],
                        "status": row[3],
                        "create_time": row[4],
                    }
                    for row in cursor
                ]

    except oracledb.Error as error:
        flash(
            f"Oracle 查询失败：\n{oracle_error_text(error)}",
            "error",
        )

    return render_template(
        "areas.html",
        active_page="areas",
        areas=areas,
    )


@app.route("/areas/new", methods=["GET", "POST"])
@login_required
def area_create():
    form_data = {
        "area_code": "",
        "area_name": "",
        "status": "1",
    }

    if request.method == "POST":
        form_data = {
            "area_code": request.form.get(
                "area_code",
                "",
            )
            .strip()
            .upper(),
            "area_name": request.form.get(
                "area_name",
                "",
            ).strip(),
            "status": request.form.get("status", "1"),
        }

        if not form_data["area_code"]:
            flash("请输入界区编码。", "error")
        elif not form_data["area_name"]:
            flash("请输入界区名称。", "error")
        elif form_data["status"] not in {"0", "1"}:
            flash("界区状态不正确。", "error")
        else:
            try:
                with get_connection() as connection:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            """
                            INSERT INTO PM_AREA (
                                AREA_ID,
                                AREA_CODE,
                                AREA_NAME,
                                STATUS
                            )
                            VALUES (
                                PM_AREA_SEQ.NEXTVAL,
                                :area_code,
                                :area_name,
                                :status
                            )
                            """,
                            {
                                "area_code": form_data["area_code"],
                                "area_name": form_data["area_name"],
                                "status": int(form_data["status"]),
                            },
                        )
                    connection.commit()

                flash("界区保存成功。", "success")
                record_operation(
                    "界区管理",
                    "新增",
                    form_data["area_code"],
                    f"新增界区：{form_data['area_name']}",
                )
                return redirect(url_for("area_list"))

            except oracledb.Error as error:
                error_text = oracle_error_text(error)
                record_operation(
                    "界区管理",
                    "新增",
                    form_data["area_code"],
                    "界区新增失败",
                    "FAILED",
                    error_text,
                )
                flash(
                    f"Oracle 保存失败：\n{error_text}",
                    "error",
                )

    return render_template(
        "area_form.html",
        active_page="areas",
        page_title="新增界区",
        form_description="数据将真实写入 SMESLAB.PM_AREA",
        submit_label="保存界区",
        form_data=form_data,
    )


@app.route("/areas/<int:area_id>/edit", methods=["GET", "POST"])
@login_required
def area_edit(area_id):
    if request.method == "GET":
        try:
            with get_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT AREA_CODE, AREA_NAME, STATUS
                        FROM PM_AREA
                        WHERE AREA_ID = :area_id
                        """,
                        {"area_id": area_id},
                    )
                    area = cursor.fetchone()

            if area is None:
                flash("没有找到指定的界区。", "error")
                return redirect(url_for("area_list"))

            form_data = {
                "area_code": area[0],
                "area_name": area[1],
                "status": str(area[2]),
            }

        except oracledb.Error as error:
            flash(
                f"Oracle 查询失败：\n{oracle_error_text(error)}",
                "error",
            )
            return redirect(url_for("area_list"))

    else:
        form_data = {
            "area_code": request.form.get(
                "area_code",
                "",
            )
            .strip()
            .upper(),
            "area_name": request.form.get(
                "area_name",
                "",
            ).strip(),
            "status": request.form.get("status", "1"),
        }

        if not form_data["area_code"]:
            flash("请输入界区编码。", "error")
        elif not form_data["area_name"]:
            flash("请输入界区名称。", "error")
        elif form_data["status"] not in {"0", "1"}:
            flash("界区状态不正确。", "error")
        else:
            try:
                with get_connection() as connection:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            """
                            SELECT AREA_NAME
                            FROM PM_AREA
                            WHERE AREA_ID = :area_id
                            """,
                            {"area_id": area_id},
                        )
                        current_area = cursor.fetchone()

                        if current_area is None:
                            flash("没有找到指定的界区。", "error")
                            return redirect(url_for("area_list"))

                        cursor.execute(
                            """
                            SELECT COUNT(*)
                            FROM PM_UNIT
                            WHERE AREA_NAME = :area_name
                            """,
                            {"area_name": current_area[0]},
                        )
                        unit_count = cursor.fetchone()[0]

                        name_changed = form_data["area_name"] != current_area[0]
                        disabling = form_data["status"] == "0"

                        if unit_count > 0 and name_changed:
                            flash(
                                "该界区已有装置，不能直接修改界区名称。",
                                "error",
                            )
                        elif unit_count > 0 and disabling:
                            flash(
                                "该界区已有装置，不能停用。",
                                "error",
                            )
                        else:
                            cursor.execute(
                                """
                                UPDATE PM_AREA
                                   SET AREA_CODE = :area_code,
                                       AREA_NAME = :area_name,
                                       STATUS = :status
                                 WHERE AREA_ID = :area_id
                                """,
                                {
                                    "area_code": form_data["area_code"],
                                    "area_name": form_data["area_name"],
                                    "status": int(form_data["status"]),
                                    "area_id": area_id,
                                },
                            )
                            connection.commit()
                            flash("界区修改成功。", "success")
                            record_operation(
                                "界区管理",
                                "修改",
                                form_data["area_code"],
                                f"修改界区：{form_data['area_name']}",
                            )
                            return redirect(url_for("area_list"))

            except oracledb.Error as error:
                flash(
                    f"Oracle 修改失败：\n{oracle_error_text(error)}",
                    "error",
                )

    return render_template(
        "area_form.html",
        active_page="areas",
        page_title="修改界区",
        form_description=f"正在修改 AREA_ID = {area_id}",
        submit_label="保存修改",
        form_data=form_data,
    )


@app.post("/areas/<int:area_id>/delete")
@login_required
def area_delete(area_id):
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT AREA_NAME
                    FROM PM_AREA
                    WHERE AREA_ID = :area_id
                    """,
                    {"area_id": area_id},
                )
                area = cursor.fetchone()

                if area is None:
                    flash("没有找到指定的界区。", "error")
                    return redirect(url_for("area_list"))

                area_name = area[0]
                cursor.execute(
                    """
                    SELECT COUNT(*)
                    FROM PM_UNIT
                    WHERE AREA_NAME = :area_name
                    """,
                    {"area_name": area_name},
                )
                unit_count = cursor.fetchone()[0]

                if unit_count > 0:
                    flash(
                        f"界区“{area_name}”已关联 {unit_count} 个装置，" "不能删除。",
                        "error",
                    )
                    return redirect(url_for("area_list"))

                cursor.execute(
                    """
                    DELETE FROM PM_AREA
                    WHERE AREA_ID = :area_id
                    """,
                    {"area_id": area_id},
                )
            connection.commit()

        flash(f"界区“{area_name}”已删除。", "success")
        record_operation(
            "界区管理",
            "删除",
            area_id,
            f"删除界区：{area_name}",
        )

    except oracledb.Error as error:
        flash(
            f"Oracle 删除失败：\n{oracle_error_text(error)}",
            "error",
        )

    return redirect(url_for("area_list"))


@app.get("/units")
@login_required
def unit_list():
    units = []

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    SELECT
                        UNIT_ID,
                        UNIT_CODE,
                        UNIT_NAME,
                        AREA_NAME,
                        STATUS,
                        CREATE_TIME
                    FROM PM_UNIT
                    ORDER BY UNIT_ID
                    """)
                units = [
                    {
                        "unit_id": row[0],
                        "unit_code": row[1],
                        "unit_name": row[2],
                        "area_name": row[3],
                        "status": row[4],
                        "create_time": row[5],
                    }
                    for row in cursor
                ]

    except oracledb.Error as error:
        flash(
            f"Oracle 查询失败：\n{oracle_error_text(error)}",
            "error",
        )

    return render_template(
        "units.html",
        active_page="units",
        units=units,
    )


@app.route("/units/new", methods=["GET", "POST"])
@login_required
def unit_create():
    form_data = {
        "unit_code": "",
        "unit_name": "",
        "area_name": "",
        "status": "1",
    }

    try:
        area_options = get_area_options()
    except oracledb.Error as error:
        flash(
            f"Oracle 界区查询失败：\n{oracle_error_text(error)}",
            "error",
        )
        area_options = []

    if request.method == "GET" and area_options:
        form_data["area_name"] = area_options[0]["area_name"]

    if request.method == "POST":
        form_data = {
            "unit_code": request.form.get(
                "unit_code",
                "",
            )
            .strip()
            .upper(),
            "unit_name": request.form.get(
                "unit_name",
                "",
            ).strip(),
            "area_name": request.form.get(
                "area_name",
                "",
            ).strip(),
            "status": request.form.get("status", "1"),
        }
        valid_area_names = {area["area_name"] for area in area_options}

        if not form_data["unit_code"]:
            flash("请输入装置编码。", "error")
        elif not form_data["unit_name"]:
            flash("请输入装置名称。", "error")
        elif form_data["area_name"] not in valid_area_names:
            flash("请选择一个已启用的有效界区。", "error")
        elif form_data["status"] not in {"0", "1"}:
            flash("装置状态不正确。", "error")
        else:
            try:
                with get_connection() as connection:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            """
                            INSERT INTO PM_UNIT (
                                UNIT_ID,
                                UNIT_CODE,
                                UNIT_NAME,
                                AREA_NAME,
                                STATUS,
                                CREATE_TIME
                            )
                            VALUES (
                                PM_UNIT_SEQ.NEXTVAL,
                                :unit_code,
                                :unit_name,
                                :area_name,
                                :status,
                                SYSDATE
                            )
                            """,
                            {
                                "unit_code": form_data["unit_code"],
                                "unit_name": form_data["unit_name"],
                                "area_name": form_data["area_name"],
                                "status": int(form_data["status"]),
                            },
                        )
                    connection.commit()

                flash(
                    "装置保存成功，PM_UNIT_TR_NEW 已参与校验。",
                    "success",
                )
                record_operation(
                    "装置管理",
                    "新增",
                    form_data["unit_code"],
                    (
                        f"新增装置：{form_data['unit_name']}，"
                        f"界区：{form_data['area_name']}"
                    ),
                )
                return redirect(url_for("unit_list"))

            except oracledb.Error as error:
                error_text = oracle_error_text(error)
                record_operation(
                    "装置管理",
                    "新增",
                    form_data["unit_code"],
                    "装置新增失败，PM_UNIT_TR_NEW 已参与校验",
                    "FAILED",
                    error_text,
                )
                flash(
                    f"Oracle 保存失败：\n{error_text}",
                    "error",
                )

    return render_template(
        "unit_form.html",
        active_page="units",
        page_title="新增装置",
        form_description=("保存时将真实执行 PM_UNIT_TR_NEW 触发器"),
        submit_label="保存装置",
        form_data=form_data,
        area_options=area_options,
    )


@app.route("/units/<int:unit_id>/edit", methods=["GET", "POST"])
@login_required
def unit_edit(unit_id):
    try:
        area_options = get_area_options()
    except oracledb.Error as error:
        flash(
            f"Oracle 界区查询失败：\n{oracle_error_text(error)}",
            "error",
        )
        area_options = []

    if request.method == "GET":
        try:
            with get_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT UNIT_CODE, UNIT_NAME, AREA_NAME, STATUS
                        FROM PM_UNIT
                        WHERE UNIT_ID = :unit_id
                        """,
                        {"unit_id": unit_id},
                    )
                    unit = cursor.fetchone()

            if unit is None:
                flash("没有找到指定的装置。", "error")
                return redirect(url_for("unit_list"))

            form_data = {
                "unit_code": unit[0],
                "unit_name": unit[1],
                "area_name": unit[2],
                "status": str(unit[3]),
            }

        except oracledb.Error as error:
            flash(
                f"Oracle 查询失败：\n{oracle_error_text(error)}",
                "error",
            )
            return redirect(url_for("unit_list"))

    else:
        form_data = {
            "unit_code": request.form.get(
                "unit_code",
                "",
            )
            .strip()
            .upper(),
            "unit_name": request.form.get(
                "unit_name",
                "",
            ).strip(),
            "area_name": request.form.get(
                "area_name",
                "",
            ).strip(),
            "status": request.form.get("status", "1"),
        }
        valid_area_names = {area["area_name"] for area in area_options}

        if not form_data["unit_code"]:
            flash("请输入装置编码。", "error")
        elif not form_data["unit_name"]:
            flash("请输入装置名称。", "error")
        elif form_data["area_name"] not in valid_area_names:
            flash("请选择一个已启用的有效界区。", "error")
        elif form_data["status"] not in {"0", "1"}:
            flash("装置状态不正确。", "error")
        else:
            try:
                with get_connection() as connection:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            """
                            UPDATE PM_UNIT
                               SET UNIT_CODE = :unit_code,
                                   UNIT_NAME = :unit_name,
                                   AREA_NAME = :area_name,
                                   STATUS = :status
                             WHERE UNIT_ID = :unit_id
                            """,
                            {
                                "unit_code": form_data["unit_code"],
                                "unit_name": form_data["unit_name"],
                                "area_name": form_data["area_name"],
                                "status": int(form_data["status"]),
                                "unit_id": unit_id,
                            },
                        )
                        updated_rows = cursor.rowcount

                    if updated_rows == 0:
                        connection.rollback()
                        flash("没有找到指定的装置。", "error")
                        return redirect(url_for("unit_list"))

                    connection.commit()

                flash(
                    "装置修改成功，PM_UNIT_TR_NEW 已参与校验。",
                    "success",
                )
                record_operation(
                    "装置管理",
                    "修改",
                    form_data["unit_code"],
                    (
                        f"修改装置：{form_data['unit_name']}，"
                        f"界区：{form_data['area_name']}"
                    ),
                )
                return redirect(url_for("unit_list"))

            except oracledb.Error as error:
                flash(
                    f"Oracle 修改失败：\n{oracle_error_text(error)}",
                    "error",
                )

    return render_template(
        "unit_form.html",
        active_page="units",
        page_title="修改装置",
        form_description=f"正在修改 UNIT_ID = {unit_id}",
        submit_label="保存修改",
        form_data=form_data,
        area_options=area_options,
    )


@app.post("/units/<int:unit_id>/delete")
@login_required
def unit_delete(unit_id):
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT UNIT_NAME
                    FROM PM_UNIT
                    WHERE UNIT_ID = :unit_id
                    """,
                    {"unit_id": unit_id},
                )
                unit = cursor.fetchone()

                if unit is None:
                    flash("没有找到指定的装置。", "error")
                    return redirect(url_for("unit_list"))

                cursor.execute(
                    """
                    SELECT COUNT(*)
                    FROM PM_MEASURE_POINT
                    WHERE UNIT_ID = :unit_id
                    """,
                    {"unit_id": unit_id},
                )
                point_count = cursor.fetchone()[0]

                if point_count > 0:
                    flash(
                        f"装置“{unit[0]}”已关联 {point_count} 个测量点，"
                        "不能删除。请先处理测量点。",
                        "error",
                    )
                    return redirect(url_for("unit_list"))

                cursor.execute(
                    """
                    DELETE FROM PM_UNIT
                    WHERE UNIT_ID = :unit_id
                    """,
                    {"unit_id": unit_id},
                )
            connection.commit()

        flash(f"装置“{unit[0]}”已删除。", "success")
        record_operation(
            "装置管理",
            "删除",
            unit_id,
            f"删除装置：{unit[0]}",
        )

    except oracledb.Error as error:
        flash(
            f"Oracle 删除失败：\n{oracle_error_text(error)}",
            "error",
        )

    return redirect(url_for("unit_list"))


@app.get("/measure-points")
@login_required
def measure_point_list():
    points = []
    keyword = request.args.get("keyword", "").strip()
    selected_unit_id = request.args.get("unit_id", "").strip()
    quality_filter = request.args.get("quality", "").strip().lower()
    if quality_filter not in {"warning", "error"}:
        quality_filter = ""

    try:
        unit_id = int(selected_unit_id) if selected_unit_id else None
    except ValueError:
        unit_id = None
        selected_unit_id = ""

    try:
        unit_options = get_unit_options(enabled_only=False)
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT
                        P.POINT_ID,
                        P.POINT_CODE,
                        P.POINT_NAME,
                        P.TAG_NAME,
                        P.DATA_UNIT,
                        P.STATUS,
                        P.CREATE_TIME,
                        U.UNIT_CODE,
                        U.UNIT_NAME,
                        U.AREA_NAME,
                        COUNT(D.DATA_ID) AS DATA_COUNT,
                        MAX(D.DATA_VALUE) KEEP (
                            DENSE_RANK LAST
                            ORDER BY D.DATA_TIME, D.DATA_ID
                        ) AS LATEST_VALUE,
                        MAX(D.DATA_TIME) AS LATEST_TIME,
                        MAX(D.DATA_STATUS) KEEP (
                            DENSE_RANK LAST
                            ORDER BY D.DATA_TIME, D.DATA_ID
                        ) AS LATEST_STATUS
                    FROM PM_MEASURE_POINT P
                    JOIN PM_UNIT U ON U.UNIT_ID = P.UNIT_ID
                    LEFT JOIN PM_POINT_DATA D ON D.POINT_ID = P.POINT_ID
                                        WHERE (:unit_id IS NULL OR P.UNIT_ID = :unit_id)
                                            AND (
                                                    :quality_filter IS NULL
                                                    OR (:quality_filter = 'warning' AND NOT EXISTS (
                                                            SELECT 1 FROM PM_POINT_DATA DW
                                                            WHERE DW.POINT_ID = P.POINT_ID
                                                    ))
                                                    OR (:quality_filter = 'error' AND EXISTS (
                                                            SELECT 1 FROM PM_POINT_DATA DE
                                                            WHERE DE.POINT_ID = P.POINT_ID
                                                                AND DE.DATA_STATUS = 0
                                                    ))
                                            )
                      AND (
                          :keyword IS NULL
                          OR UPPER(P.POINT_CODE) LIKE :keyword_like
                          OR UPPER(P.POINT_NAME) LIKE :keyword_like
                          OR UPPER(NVL(P.TAG_NAME, '')) LIKE :keyword_like
                      )
                    GROUP BY
                        P.POINT_ID,
                        P.POINT_CODE,
                        P.POINT_NAME,
                        P.TAG_NAME,
                        P.DATA_UNIT,
                        P.STATUS,
                        P.CREATE_TIME,
                        U.UNIT_CODE,
                        U.UNIT_NAME,
                        U.AREA_NAME
                                        ORDER BY
                                                CASE
                                                        WHEN P.STATUS = 0
                                                            OR MAX(CASE WHEN D.DATA_STATUS = 0 THEN 1 ELSE 0 END) = 1
                                                        THEN 0
                                                        WHEN COUNT(D.DATA_ID) = 0 THEN 1
                                                        ELSE 2
                                                END,
                                                U.UNIT_CODE, P.POINT_CODE
                    """,
                    {
                        "unit_id": unit_id,
                        "quality_filter": quality_filter or None,
                        "keyword": keyword.upper() or None,
                        "keyword_like": f"%{keyword.upper()}%",
                    },
                )
                points = [
                    {
                        "point_id": row[0],
                        "point_code": row[1],
                        "point_name": row[2],
                        "tag_name": row[3],
                        "data_unit": row[4],
                        "status": row[5],
                        "create_time": row[6],
                        "unit_code": row[7],
                        "unit_name": row[8],
                        "area_name": row[9],
                        "data_count": row[10],
                        "latest_value": row[11],
                        "latest_time": row[12],
                        "latest_status": row[13],
                    }
                    for row in cursor
                ]
    except oracledb.Error as error:
        unit_options = []
        flash(
            f"Oracle 查询失败：\n{oracle_error_text(error)}",
            "error",
        )

    return render_template(
        "measure_points.html",
        active_page="points",
        points=points,
        unit_options=unit_options,
        keyword=keyword,
        selected_unit_id=selected_unit_id,
        quality_filter=quality_filter,
    )


@app.route("/measure-points/new", methods=["GET", "POST"])
@login_required
def measure_point_create():
    form_data = {
        "point_code": "",
        "point_name": "",
        "unit_id": "",
        "tag_name": "",
        "data_unit": "",
        "status": "1",
    }

    try:
        unit_options = get_unit_options()
    except oracledb.Error as error:
        unit_options = []
        flash(
            f"Oracle 装置查询失败：\n{oracle_error_text(error)}",
            "error",
        )

    if request.method == "GET" and unit_options:
        form_data["unit_id"] = str(unit_options[0]["unit_id"])

    if request.method == "POST":
        form_data = {
            "point_code": request.form.get("point_code", "").strip().upper(),
            "point_name": request.form.get("point_name", "").strip(),
            "unit_id": request.form.get("unit_id", "").strip(),
            "tag_name": request.form.get("tag_name", "").strip().upper(),
            "data_unit": request.form.get("data_unit", "").strip(),
            "status": request.form.get("status", "1"),
        }
        valid_unit_ids = {str(unit["unit_id"]) for unit in unit_options}

        if not form_data["point_code"]:
            flash("请输入测量点编码。", "error")
        elif not form_data["point_name"]:
            flash("请输入测量点名称。", "error")
        elif form_data["unit_id"] not in valid_unit_ids:
            flash("请选择一个已启用的有效装置。", "error")
        elif form_data["status"] not in {"0", "1"}:
            flash("测量点状态不正确。", "error")
        else:
            try:
                with get_connection() as connection:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            """
                            INSERT INTO PM_MEASURE_POINT (
                                POINT_ID,
                                POINT_CODE,
                                POINT_NAME,
                                UNIT_ID,
                                TAG_NAME,
                                DATA_UNIT,
                                STATUS,
                                CREATE_TIME
                            )
                            VALUES (
                                PM_MEASURE_POINT_SEQ.NEXTVAL,
                                :point_code,
                                :point_name,
                                :unit_id,
                                :tag_name,
                                :data_unit,
                                :status,
                                SYSDATE
                            )
                            """,
                            {
                                "point_code": form_data["point_code"],
                                "point_name": form_data["point_name"],
                                "unit_id": int(form_data["unit_id"]),
                                "tag_name": form_data["tag_name"] or None,
                                "data_unit": form_data["data_unit"] or None,
                                "status": int(form_data["status"]),
                            },
                        )
                    connection.commit()

                record_operation(
                    "测量点管理",
                    "新增",
                    form_data["point_code"],
                    f"新增测量点：{form_data['point_name']}",
                )
                flash("测量点保存成功。", "success")
                return redirect(url_for("measure_point_list"))
            except oracledb.Error as error:
                error_text = oracle_error_text(error)
                record_operation(
                    "测量点管理",
                    "新增",
                    form_data["point_code"],
                    "测量点新增失败",
                    "FAILED",
                    error_text,
                )
                flash(f"Oracle 保存失败：\n{error_text}", "error")

    return render_template(
        "measure_point_form.html",
        active_page="points",
        page_title="新增测量点",
        form_description="建立装置与仪表位号之间的业务关系",
        submit_label="保存测量点",
        form_data=form_data,
        unit_options=unit_options,
    )


@app.route("/measure-points/<int:point_id>/edit", methods=["GET", "POST"])
@login_required
def measure_point_edit(point_id):
    try:
        unit_options = get_unit_options(enabled_only=False)
    except oracledb.Error as error:
        unit_options = []
        flash(
            f"Oracle 装置查询失败：\n{oracle_error_text(error)}",
            "error",
        )

    if request.method == "GET":
        try:
            with get_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT
                            POINT_CODE,
                            POINT_NAME,
                            UNIT_ID,
                            TAG_NAME,
                            DATA_UNIT,
                            STATUS
                        FROM PM_MEASURE_POINT
                        WHERE POINT_ID = :point_id
                        """,
                        {"point_id": point_id},
                    )
                    point = cursor.fetchone()

            if point is None:
                flash("没有找到指定的测量点。", "error")
                return redirect(url_for("measure_point_list"))

            form_data = {
                "point_code": point[0],
                "point_name": point[1],
                "unit_id": str(point[2]),
                "tag_name": point[3] or "",
                "data_unit": point[4] or "",
                "status": str(point[5]),
            }
        except oracledb.Error as error:
            flash(
                f"Oracle 查询失败：\n{oracle_error_text(error)}",
                "error",
            )
            return redirect(url_for("measure_point_list"))
    else:
        form_data = {
            "point_code": request.form.get("point_code", "").strip().upper(),
            "point_name": request.form.get("point_name", "").strip(),
            "unit_id": request.form.get("unit_id", "").strip(),
            "tag_name": request.form.get("tag_name", "").strip().upper(),
            "data_unit": request.form.get("data_unit", "").strip(),
            "status": request.form.get("status", "1"),
        }
        valid_unit_ids = {str(unit["unit_id"]) for unit in unit_options}

        if not form_data["point_code"]:
            flash("请输入测量点编码。", "error")
        elif not form_data["point_name"]:
            flash("请输入测量点名称。", "error")
        elif form_data["unit_id"] not in valid_unit_ids:
            flash("请选择有效装置。", "error")
        elif form_data["status"] not in {"0", "1"}:
            flash("测量点状态不正确。", "error")
        else:
            try:
                with get_connection() as connection:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            """
                            UPDATE PM_MEASURE_POINT
                               SET POINT_CODE = :point_code,
                                   POINT_NAME = :point_name,
                                   UNIT_ID = :unit_id,
                                   TAG_NAME = :tag_name,
                                   DATA_UNIT = :data_unit,
                                   STATUS = :status
                             WHERE POINT_ID = :point_id
                            """,
                            {
                                "point_code": form_data["point_code"],
                                "point_name": form_data["point_name"],
                                "unit_id": int(form_data["unit_id"]),
                                "tag_name": form_data["tag_name"] or None,
                                "data_unit": form_data["data_unit"] or None,
                                "status": int(form_data["status"]),
                                "point_id": point_id,
                            },
                        )
                        updated_rows = cursor.rowcount
                    if updated_rows == 0:
                        connection.rollback()
                        flash("没有找到指定的测量点。", "error")
                        return redirect(url_for("measure_point_list"))
                    connection.commit()

                record_operation(
                    "测量点管理",
                    "修改",
                    form_data["point_code"],
                    f"修改测量点：{form_data['point_name']}",
                )
                flash("测量点修改成功。", "success")
                return redirect(url_for("measure_point_list"))
            except oracledb.Error as error:
                error_text = oracle_error_text(error)
                record_operation(
                    "测量点管理",
                    "修改",
                    form_data["point_code"],
                    "测量点修改失败",
                    "FAILED",
                    error_text,
                )
                flash(f"Oracle 修改失败：\n{error_text}", "error")

    return render_template(
        "measure_point_form.html",
        active_page="points",
        page_title="修改测量点",
        form_description=f"正在修改 POINT_ID = {point_id}",
        submit_label="保存修改",
        form_data=form_data,
        unit_options=unit_options,
    )


@app.post("/measure-points/<int:point_id>/delete")
@login_required
def measure_point_delete(point_id):
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT POINT_CODE, POINT_NAME
                    FROM PM_MEASURE_POINT
                    WHERE POINT_ID = :point_id
                    """,
                    {"point_id": point_id},
                )
                point = cursor.fetchone()
                if point is None:
                    flash("没有找到指定的测量点。", "error")
                    return redirect(url_for("measure_point_list"))

                cursor.execute(
                    "SELECT COUNT(*) FROM PM_POINT_DATA WHERE POINT_ID = :point_id",
                    {"point_id": point_id},
                )
                data_count = cursor.fetchone()[0]
                if data_count > 0:
                    flash(
                        f"测量点“{point[1]}”已有 {data_count} 条采集数据，"
                        "不能删除。可将其状态改为停用。",
                        "error",
                    )
                    return redirect(url_for("measure_point_list"))

                cursor.execute(
                    "DELETE FROM PM_MEASURE_POINT WHERE POINT_ID = :point_id",
                    {"point_id": point_id},
                )
            connection.commit()

        record_operation(
            "测量点管理",
            "删除",
            point[0],
            f"删除测量点：{point[1]}",
        )
        flash(f"测量点“{point[1]}”已删除。", "success")
    except oracledb.Error as error:
        flash(f"Oracle 删除失败：\n{oracle_error_text(error)}", "error")

    return redirect(url_for("measure_point_list"))


@app.get("/point-data")
@login_required
def point_data_list():
    readings = []
    selected_point_id = request.args.get("point_id", "").strip()
    quality_filter = request.args.get("quality", "").strip().lower()
    if quality_filter != "error":
        quality_filter = ""
    try:
        point_id = int(selected_point_id) if selected_point_id else None
    except ValueError:
        point_id = None
        selected_point_id = ""

    try:
        point_options = get_point_options(enabled_only=False)
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT
                        D.DATA_ID,
                        D.DATA_TIME,
                        D.DATA_VALUE,
                        D.DATA_STATUS,
                        D.CREATE_TIME,
                        P.POINT_ID,
                        P.POINT_CODE,
                        P.POINT_NAME,
                        P.TAG_NAME,
                        P.DATA_UNIT,
                        U.UNIT_CODE,
                        U.UNIT_NAME,
                        U.AREA_NAME
                    FROM PM_POINT_DATA D
                    JOIN PM_MEASURE_POINT P ON P.POINT_ID = D.POINT_ID
                    JOIN PM_UNIT U ON U.UNIT_ID = P.UNIT_ID
                                        WHERE (:point_id IS NULL OR D.POINT_ID = :point_id)
                                            AND (:quality_filter IS NULL OR D.DATA_STATUS = 0)
                                        ORDER BY
                                                CASE WHEN D.DATA_STATUS = 0 THEN 0 ELSE 1 END,
                                                D.DATA_TIME DESC, D.DATA_ID DESC
                    FETCH FIRST 200 ROWS ONLY
                    """,
                    {
                        "point_id": point_id,
                        "quality_filter": quality_filter or None,
                    },
                )
                readings = [
                    {
                        "data_id": row[0],
                        "data_time": row[1],
                        "data_value": row[2],
                        "data_status": row[3],
                        "create_time": row[4],
                        "point_id": row[5],
                        "point_code": row[6],
                        "point_name": row[7],
                        "tag_name": row[8],
                        "data_unit": row[9],
                        "unit_code": row[10],
                        "unit_name": row[11],
                        "area_name": row[12],
                    }
                    for row in cursor
                ]
    except oracledb.Error as error:
        point_options = []
        flash(f"Oracle 查询失败：\n{oracle_error_text(error)}", "error")

    return render_template(
        "point_data.html",
        active_page="data",
        readings=readings,
        point_options=point_options,
        selected_point_id=selected_point_id,
        quality_filter=quality_filter,
    )


@app.route("/point-data/new", methods=["GET", "POST"])
@login_required
def point_data_create():
    form_data = {
        "point_id": request.args.get("point_id", "").strip(),
        "data_time": datetime.now().strftime("%Y-%m-%dT%H:%M"),
        "data_value": "",
        "data_status": "1",
    }

    try:
        point_options = get_point_options()
    except oracledb.Error as error:
        point_options = []
        flash(
            f"Oracle 测量点查询失败：\n{oracle_error_text(error)}",
            "error",
        )

    valid_point_ids = {str(point["point_id"]) for point in point_options}
    if not form_data["point_id"] and point_options:
        form_data["point_id"] = str(point_options[0]["point_id"])

    if request.method == "POST":
        form_data = {
            "point_id": request.form.get("point_id", "").strip(),
            "data_time": request.form.get("data_time", "").strip(),
            "data_value": request.form.get("data_value", "").strip(),
            "data_status": request.form.get("data_status", "1"),
        }
        data_time = parse_local_datetime(form_data["data_time"])
        try:
            data_value = Decimal(form_data["data_value"])
            value_is_valid = data_value.is_finite()
        except (InvalidOperation, ValueError):
            data_value = None
            value_is_valid = False

        if form_data["point_id"] not in valid_point_ids:
            flash("请选择一个已启用的有效测量点。", "error")
        elif data_time is None:
            flash("采集时间格式不正确。", "error")
        elif not value_is_valid:
            flash("请输入有效的数值。", "error")
        elif form_data["data_status"] not in {"0", "1"}:
            flash("数据状态不正确。", "error")
        else:
            selected_point = next(
                point
                for point in point_options
                if str(point["point_id"]) == form_data["point_id"]
            )
            try:
                with get_connection() as connection:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            """
                            INSERT INTO PM_POINT_DATA (
                                DATA_ID,
                                POINT_ID,
                                DATA_TIME,
                                DATA_VALUE,
                                DATA_STATUS,
                                CREATE_TIME
                            )
                            VALUES (
                                PM_POINT_DATA_SEQ.NEXTVAL,
                                :point_id,
                                :data_time,
                                :data_value,
                                :data_status,
                                SYSDATE
                            )
                            """,
                            {
                                "point_id": int(form_data["point_id"]),
                                "data_time": data_time,
                                "data_value": data_value,
                                "data_status": int(form_data["data_status"]),
                            },
                        )
                    connection.commit()

                record_operation(
                    "采集数据",
                    "录入",
                    selected_point["point_code"],
                    (
                        f"{form_data['data_time']} = {form_data['data_value']} "
                        f"{selected_point['data_unit'] or ''}"
                    ).strip(),
                )
                flash("采集数据保存成功。", "success")
                return redirect(
                    url_for(
                        "point_data_list",
                        point_id=form_data["point_id"],
                    )
                )
            except oracledb.Error as error:
                error_text = oracle_error_text(error)
                record_operation(
                    "采集数据",
                    "录入",
                    form_data["point_id"],
                    "采集数据录入失败",
                    "FAILED",
                    error_text,
                )
                flash(f"Oracle 保存失败：\n{error_text}", "error")

    return render_template(
        "point_data_form.html",
        active_page="data",
        page_title="录入采集数据",
        form_description="模拟仪表值进入 PM_POINT_DATA",
        submit_label="保存数据",
        form_data=form_data,
        point_options=point_options,
        editing=False,
    )


@app.route("/point-data/<int:data_id>/edit", methods=["GET", "POST"])
@login_required
def point_data_edit(data_id):
    try:
        point_options = get_point_options(enabled_only=False)
    except oracledb.Error as error:
        point_options = []
        flash(
            f"Oracle 测量点查询失败：\n{oracle_error_text(error)}",
            "error",
        )

    if request.method == "GET":
        try:
            with get_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT POINT_ID, DATA_TIME, DATA_VALUE, DATA_STATUS
                        FROM PM_POINT_DATA
                        WHERE DATA_ID = :data_id
                        """,
                        {"data_id": data_id},
                    )
                    reading = cursor.fetchone()
            if reading is None:
                flash("没有找到指定的采集数据。", "error")
                return redirect(url_for("point_data_list"))
            form_data = {
                "point_id": str(reading[0]),
                "data_time": reading[1].strftime("%Y-%m-%dT%H:%M"),
                "data_value": str(reading[2]) if reading[2] is not None else "",
                "data_status": str(reading[3] if reading[3] is not None else 1),
            }
        except oracledb.Error as error:
            flash(f"Oracle 查询失败：\n{oracle_error_text(error)}", "error")
            return redirect(url_for("point_data_list"))
    else:
        form_data = {
            "point_id": request.form.get("point_id", "").strip(),
            "data_time": request.form.get("data_time", "").strip(),
            "data_value": request.form.get("data_value", "").strip(),
            "data_status": request.form.get("data_status", "1"),
        }
        valid_point_ids = {str(point["point_id"]) for point in point_options}
        data_time = parse_local_datetime(form_data["data_time"])
        try:
            data_value = Decimal(form_data["data_value"])
            value_is_valid = data_value.is_finite()
        except (InvalidOperation, ValueError):
            data_value = None
            value_is_valid = False

        if form_data["point_id"] not in valid_point_ids:
            flash("请选择有效测量点。", "error")
        elif data_time is None:
            flash("采集时间格式不正确。", "error")
        elif not value_is_valid:
            flash("请输入有效的数值。", "error")
        elif form_data["data_status"] not in {"0", "1"}:
            flash("数据状态不正确。", "error")
        else:
            try:
                with get_connection() as connection:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            """
                            UPDATE PM_POINT_DATA
                               SET POINT_ID = :point_id,
                                   DATA_TIME = :data_time,
                                   DATA_VALUE = :data_value,
                                   DATA_STATUS = :data_status
                             WHERE DATA_ID = :data_id
                            """,
                            {
                                "point_id": int(form_data["point_id"]),
                                "data_time": data_time,
                                "data_value": data_value,
                                "data_status": int(form_data["data_status"]),
                                "data_id": data_id,
                            },
                        )
                        updated_rows = cursor.rowcount
                    if updated_rows == 0:
                        connection.rollback()
                        flash("没有找到指定的采集数据。", "error")
                        return redirect(url_for("point_data_list"))
                    connection.commit()

                record_operation(
                    "采集数据",
                    "修正",
                    data_id,
                    f"修正采集值为 {form_data['data_value']}",
                )
                flash("采集数据修改成功。", "success")
                return redirect(
                    url_for(
                        "point_data_list",
                        point_id=form_data["point_id"],
                    )
                )
            except oracledb.Error as error:
                error_text = oracle_error_text(error)
                record_operation(
                    "采集数据",
                    "修正",
                    data_id,
                    "采集数据修改失败",
                    "FAILED",
                    error_text,
                )
                flash(f"Oracle 修改失败：\n{error_text}", "error")

    return render_template(
        "point_data_form.html",
        active_page="data",
        page_title="修正采集数据",
        form_description=f"正在修改 DATA_ID = {data_id}",
        submit_label="保存修改",
        form_data=form_data,
        point_options=point_options,
        editing=True,
    )


@app.post("/point-data/<int:data_id>/delete")
@login_required
def point_data_delete(data_id):
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT D.POINT_ID, P.POINT_CODE, D.DATA_TIME, D.DATA_VALUE
                    FROM PM_POINT_DATA D
                    JOIN PM_MEASURE_POINT P ON P.POINT_ID = D.POINT_ID
                    WHERE D.DATA_ID = :data_id
                    """,
                    {"data_id": data_id},
                )
                reading = cursor.fetchone()
                if reading is None:
                    flash("没有找到指定的采集数据。", "error")
                    return redirect(url_for("point_data_list"))
                cursor.execute(
                    "DELETE FROM PM_POINT_DATA WHERE DATA_ID = :data_id",
                    {"data_id": data_id},
                )
            connection.commit()

        record_operation(
            "采集数据",
            "删除",
            data_id,
            (
                f"删除 {reading[1]} 在 "
                f"{reading[2].strftime('%Y-%m-%d %H:%M')} 的值 {reading[3]}"
            ),
        )
        flash("采集数据已删除。", "success")
        return redirect(url_for("point_data_list", point_id=reading[0]))
    except oracledb.Error as error:
        flash(f"Oracle 删除失败：\n{oracle_error_text(error)}", "error")
        return redirect(url_for("point_data_list"))


@app.get("/operation-logs")
@login_required
def operation_log_list():
    logs = []
    selected_module = request.args.get("module", "").strip()
    selected_result = request.args.get("result", "").strip().upper()
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT
                        LOG_ID,
                        USERNAME,
                        MODULE_NAME,
                        ACTION_NAME,
                        BUSINESS_KEY,
                        DETAIL_TEXT,
                        RESULT_STATUS,
                        ERROR_MESSAGE,
                        CREATE_TIME
                    FROM APP_OPERATION_LOG
                    WHERE (:module_name IS NULL OR MODULE_NAME = :module_name)
                      AND (:result_status IS NULL OR RESULT_STATUS = :result_status)
                    ORDER BY CREATE_TIME DESC, LOG_ID DESC
                    FETCH FIRST 300 ROWS ONLY
                    """,
                    {
                        "module_name": selected_module or None,
                        "result_status": selected_result or None,
                    },
                )
                logs = [
                    {
                        "log_id": row[0],
                        "username": row[1],
                        "module_name": row[2],
                        "action_name": row[3],
                        "business_key": row[4],
                        "detail_text": row[5],
                        "result_status": row[6],
                        "error_message": row[7],
                        "create_time": row[8],
                    }
                    for row in cursor
                ]
                cursor.execute("""
                    SELECT DISTINCT MODULE_NAME
                    FROM APP_OPERATION_LOG
                    ORDER BY MODULE_NAME
                    """)
                module_options = [row[0] for row in cursor]
    except oracledb.Error as error:
        module_options = []
        flash(f"Oracle 查询失败：\n{oracle_error_text(error)}", "error")

    return render_template(
        "operation_logs.html",
        active_page="logs",
        logs=logs,
        module_options=module_options,
        selected_module=selected_module,
        selected_result=selected_result,
    )


@app.get("/inout-points")
@login_required
def inout_point_list():
    points = []
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    SELECT
                        I.INOUT_ID,
                        I.INOUT_CODE,
                        I.INOUT_NAME,
                        I.DIRECTION,
                        I.MATERIAL_NAME,
                        I.STATUS,
                        I.CREATE_TIME,
                        A.AREA_CODE,
                        A.AREA_NAME,
                        COUNT(R.REL_ID) AS RELATION_COUNT,
                        SUM(
                            CASE
                                WHEN R.STATUS = 1
                                 AND R.EFFECTIVE_FROM <= SYSDATE
                                 AND (R.EFFECTIVE_TO IS NULL OR R.EFFECTIVE_TO > SYSDATE)
                                THEN 1 ELSE 0
                            END
                        ) AS CURRENT_RELATION_COUNT
                    FROM PM_INOUT_POINT I
                    JOIN PM_AREA A ON A.AREA_ID = I.AREA_ID
                    LEFT JOIN PM_INOUT_METER_REL R ON R.INOUT_ID = I.INOUT_ID
                    GROUP BY
                        I.INOUT_ID,
                        I.INOUT_CODE,
                        I.INOUT_NAME,
                        I.DIRECTION,
                        I.MATERIAL_NAME,
                        I.STATUS,
                        I.CREATE_TIME,
                        A.AREA_CODE,
                        A.AREA_NAME
                    ORDER BY I.INOUT_CODE
                    """)
                points = [
                    {
                        "inout_id": row[0],
                        "inout_code": row[1],
                        "inout_name": row[2],
                        "direction": row[3],
                        "material_name": row[4],
                        "status": row[5],
                        "create_time": row[6],
                        "area_code": row[7],
                        "area_name": row[8],
                        "relation_count": row[9],
                        "current_relation_count": row[10] or 0,
                    }
                    for row in cursor
                ]
    except oracledb.Error as error:
        flash(f"Oracle 查询失败：\n{oracle_error_text(error)}", "error")

    return render_template(
        "inout_points.html",
        active_page="inout",
        points=points,
    )


@app.route("/inout-points/new", methods=["GET", "POST"])
@login_required
def inout_point_create():
    form_data = {
        "inout_code": "",
        "inout_name": "",
        "area_id": "",
        "direction": "IN",
        "material_name": "",
        "status": "1",
    }
    try:
        area_options = get_area_options()
    except oracledb.Error as error:
        area_options = []
        flash(f"Oracle 界区查询失败：\n{oracle_error_text(error)}", "error")

    if request.method == "GET" and area_options:
        form_data["area_id"] = str(area_options[0]["area_id"])

    if request.method == "POST":
        form_data = {
            "inout_code": request.form.get("inout_code", "").strip().upper(),
            "inout_name": request.form.get("inout_name", "").strip(),
            "area_id": request.form.get("area_id", "").strip(),
            "direction": request.form.get("direction", "IN").strip().upper(),
            "material_name": request.form.get("material_name", "").strip(),
            "status": request.form.get("status", "1"),
        }
        valid_area_ids = {str(area["area_id"]) for area in area_options}
        if not form_data["inout_code"]:
            flash("请输入进出厂点编码。", "error")
        elif not form_data["inout_name"]:
            flash("请输入进出厂点名称。", "error")
        elif form_data["area_id"] not in valid_area_ids:
            flash("请选择一个已启用的有效界区。", "error")
        elif form_data["direction"] not in {"IN", "OUT"}:
            flash("请选择进厂或出厂方向。", "error")
        elif form_data["status"] not in {"0", "1"}:
            flash("状态不正确。", "error")
        else:
            try:
                with get_connection() as connection:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            """
                            INSERT INTO PM_INOUT_POINT (
                                INOUT_ID, INOUT_CODE, INOUT_NAME, AREA_ID,
                                DIRECTION, MATERIAL_NAME, STATUS, CREATE_TIME
                            )
                            VALUES (
                                PM_INOUT_POINT_SEQ.NEXTVAL,
                                :inout_code, :inout_name, :area_id,
                                :direction, :material_name, :status, SYSDATE
                            )
                            """,
                            {
                                "inout_code": form_data["inout_code"],
                                "inout_name": form_data["inout_name"],
                                "area_id": int(form_data["area_id"]),
                                "direction": form_data["direction"],
                                "material_name": form_data["material_name"] or None,
                                "status": int(form_data["status"]),
                            },
                        )
                    connection.commit()
                record_operation(
                    "进出厂点",
                    "新增",
                    form_data["inout_code"],
                    f"新增进出厂点：{form_data['inout_name']}",
                )
                flash("进出厂点保存成功。", "success")
                return redirect(url_for("inout_point_list"))
            except oracledb.Error as error:
                error_text = oracle_error_text(error)
                record_operation(
                    "进出厂点",
                    "新增",
                    form_data["inout_code"],
                    "进出厂点新增失败",
                    "FAILED",
                    error_text,
                )
                flash(f"Oracle 保存失败：\n{error_text}", "error")

    return render_template(
        "inout_point_form.html",
        active_page="inout",
        page_title="新增进出厂点",
        form_description="建立收付物料在工厂模型中的业务入口或出口",
        submit_label="保存进出厂点",
        form_data=form_data,
        area_options=area_options,
    )


@app.route("/inout-points/<int:inout_id>/edit", methods=["GET", "POST"])
@login_required
def inout_point_edit(inout_id):
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT AREA_ID, AREA_CODE, AREA_NAME FROM PM_AREA ORDER BY AREA_CODE"
                )
                area_options = [
                    {"area_id": row[0], "area_code": row[1], "area_name": row[2]}
                    for row in cursor
                ]
    except oracledb.Error as error:
        area_options = []
        flash(f"Oracle 界区查询失败：\n{oracle_error_text(error)}", "error")

    if request.method == "GET":
        try:
            with get_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT INOUT_CODE, INOUT_NAME, AREA_ID, DIRECTION,
                               MATERIAL_NAME, STATUS
                        FROM PM_INOUT_POINT
                        WHERE INOUT_ID = :inout_id
                        """,
                        {"inout_id": inout_id},
                    )
                    point = cursor.fetchone()
            if point is None:
                flash("没有找到指定的进出厂点。", "error")
                return redirect(url_for("inout_point_list"))
            form_data = {
                "inout_code": point[0],
                "inout_name": point[1],
                "area_id": str(point[2]),
                "direction": point[3],
                "material_name": point[4] or "",
                "status": str(point[5]),
            }
        except oracledb.Error as error:
            flash(f"Oracle 查询失败：\n{oracle_error_text(error)}", "error")
            return redirect(url_for("inout_point_list"))
    else:
        form_data = {
            "inout_code": request.form.get("inout_code", "").strip().upper(),
            "inout_name": request.form.get("inout_name", "").strip(),
            "area_id": request.form.get("area_id", "").strip(),
            "direction": request.form.get("direction", "IN").strip().upper(),
            "material_name": request.form.get("material_name", "").strip(),
            "status": request.form.get("status", "1"),
        }
        valid_area_ids = {str(area["area_id"]) for area in area_options}
        if not form_data["inout_code"]:
            flash("请输入进出厂点编码。", "error")
        elif not form_data["inout_name"]:
            flash("请输入进出厂点名称。", "error")
        elif form_data["area_id"] not in valid_area_ids:
            flash("请选择有效界区。", "error")
        elif form_data["direction"] not in {"IN", "OUT"}:
            flash("请选择进厂或出厂方向。", "error")
        elif form_data["status"] not in {"0", "1"}:
            flash("状态不正确。", "error")
        else:
            try:
                with get_connection() as connection:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            """
                            UPDATE PM_INOUT_POINT
                               SET INOUT_CODE = :inout_code,
                                   INOUT_NAME = :inout_name,
                                   AREA_ID = :area_id,
                                   DIRECTION = :direction,
                                   MATERIAL_NAME = :material_name,
                                   STATUS = :status
                             WHERE INOUT_ID = :inout_id
                            """,
                            {
                                "inout_code": form_data["inout_code"],
                                "inout_name": form_data["inout_name"],
                                "area_id": int(form_data["area_id"]),
                                "direction": form_data["direction"],
                                "material_name": form_data["material_name"] or None,
                                "status": int(form_data["status"]),
                                "inout_id": inout_id,
                            },
                        )
                        updated_rows = cursor.rowcount
                    if updated_rows == 0:
                        connection.rollback()
                        flash("没有找到指定的进出厂点。", "error")
                        return redirect(url_for("inout_point_list"))
                    connection.commit()
                record_operation(
                    "进出厂点",
                    "修改",
                    form_data["inout_code"],
                    f"修改进出厂点：{form_data['inout_name']}",
                )
                flash("进出厂点修改成功。", "success")
                return redirect(url_for("inout_point_list"))
            except oracledb.Error as error:
                error_text = oracle_error_text(error)
                record_operation(
                    "进出厂点",
                    "修改",
                    form_data["inout_code"],
                    "进出厂点修改失败",
                    "FAILED",
                    error_text,
                )
                flash(f"Oracle 修改失败：\n{error_text}", "error")

    return render_template(
        "inout_point_form.html",
        active_page="inout",
        page_title="修改进出厂点",
        form_description=f"正在修改 INOUT_ID = {inout_id}",
        submit_label="保存修改",
        form_data=form_data,
        area_options=area_options,
    )


@app.post("/inout-points/<int:inout_id>/delete")
@login_required
def inout_point_delete(inout_id):
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT INOUT_CODE, INOUT_NAME FROM PM_INOUT_POINT WHERE INOUT_ID=:id",
                    {"id": inout_id},
                )
                point = cursor.fetchone()
                if point is None:
                    flash("没有找到指定的进出厂点。", "error")
                    return redirect(url_for("inout_point_list"))
                cursor.execute(
                    "SELECT COUNT(*) FROM PM_INOUT_METER_REL WHERE INOUT_ID=:id",
                    {"id": inout_id},
                )
                relation_count = cursor.fetchone()[0]
                if relation_count > 0:
                    flash(
                        f"进出厂点“{point[1]}”已有 {relation_count} 条仪表关系，"
                        "不能删除。可将其状态改为停用。",
                        "error",
                    )
                    return redirect(url_for("inout_point_list"))
                cursor.execute(
                    "DELETE FROM PM_INOUT_POINT WHERE INOUT_ID=:id",
                    {"id": inout_id},
                )
            connection.commit()
        record_operation("进出厂点", "删除", point[0], f"删除进出厂点：{point[1]}")
        flash(f"进出厂点“{point[1]}”已删除。", "success")
    except oracledb.Error as error:
        flash(f"Oracle 删除失败：\n{oracle_error_text(error)}", "error")
    return redirect(url_for("inout_point_list"))


@app.get("/meter-relations")
@login_required
def meter_relation_list():
    relations = []
    selected_inout_id = request.args.get("inout_id", "").strip()
    try:
        inout_id = int(selected_inout_id) if selected_inout_id else None
    except ValueError:
        inout_id = None
        selected_inout_id = ""
    try:
        inout_options = get_inout_options(enabled_only=False)
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT
                        R.REL_ID, R.EFFECTIVE_FROM, R.EFFECTIVE_TO,
                        R.METER_ORDER, R.STATUS, R.CREATE_TIME,
                        I.INOUT_ID, I.INOUT_CODE, I.INOUT_NAME,
                        I.DIRECTION, I.MATERIAL_NAME,
                        P.POINT_ID, P.POINT_CODE, P.POINT_NAME,
                        P.TAG_NAME, P.DATA_UNIT,
                        U.UNIT_CODE, U.UNIT_NAME, U.AREA_NAME,
                        (SELECT COUNT(*) FROM PM_SHIFT_READING SR WHERE SR.REL_ID=R.REL_ID)
                    FROM PM_INOUT_METER_REL R
                    JOIN PM_INOUT_POINT I ON I.INOUT_ID = R.INOUT_ID
                    JOIN PM_MEASURE_POINT P ON P.POINT_ID = R.POINT_ID
                    JOIN PM_UNIT U ON U.UNIT_ID = P.UNIT_ID
                    WHERE (:inout_id IS NULL OR R.INOUT_ID = :inout_id)
                    ORDER BY I.INOUT_CODE, R.METER_ORDER, R.EFFECTIVE_FROM DESC
                    """,
                    {"inout_id": inout_id},
                )
                relations = [
                    {
                        "rel_id": row[0],
                        "effective_from": row[1],
                        "effective_to": row[2],
                        "meter_order": row[3],
                        "status": row[4],
                        "create_time": row[5],
                        "inout_id": row[6],
                        "inout_code": row[7],
                        "inout_name": row[8],
                        "direction": row[9],
                        "material_name": row[10],
                        "point_id": row[11],
                        "point_code": row[12],
                        "point_name": row[13],
                        "tag_name": row[14],
                        "data_unit": row[15],
                        "unit_code": row[16],
                        "unit_name": row[17],
                        "area_name": row[18],
                        "reading_count": row[19],
                        "is_current": (
                            row[4] == 1
                            and row[1] <= datetime.now()
                            and (row[2] is None or row[2] > datetime.now())
                        ),
                    }
                    for row in cursor
                ]
    except oracledb.Error as error:
        inout_options = []
        flash(f"Oracle 查询失败：\n{oracle_error_text(error)}", "error")
    return render_template(
        "meter_relations.html",
        active_page="inout",
        relations=relations,
        inout_options=inout_options,
        selected_inout_id=selected_inout_id,
    )


@app.route("/meter-relations/new", methods=["GET", "POST"])
@login_required
def meter_relation_create():
    form_data = {
        "inout_id": request.args.get("inout_id", "").strip(),
        "point_id": "",
        "effective_from": datetime.now()
        .replace(second=0, microsecond=0)
        .strftime("%Y-%m-%dT%H:%M"),
        "effective_to": "",
        "meter_order": "1",
        "status": "1",
    }
    try:
        inout_options = get_inout_options()
        point_options = get_point_options()
    except oracledb.Error as error:
        inout_options, point_options = [], []
        flash(f"Oracle 主数据查询失败：\n{oracle_error_text(error)}", "error")
    if not form_data["inout_id"] and inout_options:
        form_data["inout_id"] = str(inout_options[0]["inout_id"])
    if point_options:
        form_data["point_id"] = str(point_options[0]["point_id"])

    if request.method == "POST":
        form_data = {
            "inout_id": request.form.get("inout_id", "").strip(),
            "point_id": request.form.get("point_id", "").strip(),
            "effective_from": request.form.get("effective_from", "").strip(),
            "effective_to": request.form.get("effective_to", "").strip(),
            "meter_order": request.form.get("meter_order", "1").strip(),
            "status": request.form.get("status", "1"),
        }
        valid_inout_ids = {str(item["inout_id"]) for item in inout_options}
        valid_point_ids = {str(item["point_id"]) for item in point_options}
        effective_from = parse_local_datetime(form_data["effective_from"])
        effective_to = (
            parse_local_datetime(form_data["effective_to"])
            if form_data["effective_to"]
            else None
        )
        try:
            meter_order = int(form_data["meter_order"])
        except ValueError:
            meter_order = 0
        if form_data["inout_id"] not in valid_inout_ids:
            flash("请选择已启用的进出厂点。", "error")
        elif form_data["point_id"] not in valid_point_ids:
            flash("请选择已启用的测量点。", "error")
        elif effective_from is None:
            flash("生效时间格式不正确。", "error")
        elif form_data["effective_to"] and effective_to is None:
            flash("失效时间格式不正确。", "error")
        elif effective_to is not None and effective_to <= effective_from:
            flash("失效时间必须晚于生效时间。", "error")
        elif not 1 <= meter_order <= 99:
            flash("计量通道请输入 1 到 99。", "error")
        elif form_data["status"] not in {"0", "1"}:
            flash("关系状态不正确。", "error")
        else:
            try:
                with get_connection() as connection:
                    with connection.cursor() as cursor:
                        if (
                            form_data["status"] == "1"
                            and relation_overlap_count(
                                cursor,
                                int(form_data["inout_id"]),
                                meter_order,
                                effective_from,
                                effective_to,
                            )
                            > 0
                        ):
                            flash(
                                f"第 {meter_order} 计量通道在该时段已有有效仪表关系。"
                                "请先调整旧关系的失效时间，避免重复计量。",
                                "error",
                            )
                        else:
                            cursor.execute(
                                """
                                INSERT INTO PM_INOUT_METER_REL (
                                    REL_ID, INOUT_ID, POINT_ID, EFFECTIVE_FROM,
                                    EFFECTIVE_TO, METER_ORDER, STATUS, CREATE_TIME
                                ) VALUES (
                                    PM_INOUT_METER_REL_SEQ.NEXTVAL,
                                    :inout_id, :point_id, :effective_from,
                                    :effective_to, :meter_order, :status, SYSDATE
                                )
                                """,
                                {
                                    "inout_id": int(form_data["inout_id"]),
                                    "point_id": int(form_data["point_id"]),
                                    "effective_from": effective_from,
                                    "effective_to": effective_to,
                                    "meter_order": meter_order,
                                    "status": int(form_data["status"]),
                                },
                            )
                            connection.commit()
                            record_operation(
                                "仪表关系",
                                "新增",
                                form_data["inout_id"],
                                f"关联测量点 {form_data['point_id']}，通道 {meter_order}",
                            )
                            flash("仪表关系保存成功。", "success")
                            return redirect(
                                url_for(
                                    "meter_relation_list",
                                    inout_id=form_data["inout_id"],
                                )
                            )
            except oracledb.Error as error:
                error_text = oracle_error_text(error)
                record_operation(
                    "仪表关系",
                    "新增",
                    form_data["inout_id"],
                    "仪表关系新增失败",
                    "FAILED",
                    error_text,
                )
                flash(f"Oracle 保存失败：\n{error_text}", "error")
    return render_template(
        "meter_relation_form.html",
        active_page="inout",
        page_title="新增仪表关系",
        form_description="同一计量通道的有效期不能重叠",
        submit_label="保存关系",
        form_data=form_data,
        inout_options=inout_options,
        point_options=point_options,
    )


@app.route("/meter-relations/<int:rel_id>/edit", methods=["GET", "POST"])
@login_required
def meter_relation_edit(rel_id):
    try:
        inout_options = get_inout_options(enabled_only=False)
        point_options = get_point_options(enabled_only=False)
    except oracledb.Error as error:
        inout_options, point_options = [], []
        flash(f"Oracle 主数据查询失败：\n{oracle_error_text(error)}", "error")
    if request.method == "GET":
        try:
            with get_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT INOUT_ID, POINT_ID, EFFECTIVE_FROM, EFFECTIVE_TO,
                               METER_ORDER, STATUS
                        FROM PM_INOUT_METER_REL WHERE REL_ID=:rel_id
                        """,
                        {"rel_id": rel_id},
                    )
                    relation = cursor.fetchone()
            if relation is None:
                flash("没有找到指定的仪表关系。", "error")
                return redirect(url_for("meter_relation_list"))
            form_data = {
                "inout_id": str(relation[0]),
                "point_id": str(relation[1]),
                "effective_from": relation[2].strftime("%Y-%m-%dT%H:%M"),
                "effective_to": (
                    relation[3].strftime("%Y-%m-%dT%H:%M") if relation[3] else ""
                ),
                "meter_order": str(relation[4]),
                "status": str(relation[5]),
            }
        except oracledb.Error as error:
            flash(f"Oracle 查询失败：\n{oracle_error_text(error)}", "error")
            return redirect(url_for("meter_relation_list"))
    else:
        form_data = {
            "inout_id": request.form.get("inout_id", "").strip(),
            "point_id": request.form.get("point_id", "").strip(),
            "effective_from": request.form.get("effective_from", "").strip(),
            "effective_to": request.form.get("effective_to", "").strip(),
            "meter_order": request.form.get("meter_order", "1").strip(),
            "status": request.form.get("status", "1"),
        }
        valid_inout_ids = {str(item["inout_id"]) for item in inout_options}
        valid_point_ids = {str(item["point_id"]) for item in point_options}
        effective_from = parse_local_datetime(form_data["effective_from"])
        effective_to = (
            parse_local_datetime(form_data["effective_to"])
            if form_data["effective_to"]
            else None
        )
        try:
            meter_order = int(form_data["meter_order"])
        except ValueError:
            meter_order = 0
        if form_data["inout_id"] not in valid_inout_ids:
            flash("请选择有效进出厂点。", "error")
        elif form_data["point_id"] not in valid_point_ids:
            flash("请选择有效测量点。", "error")
        elif effective_from is None:
            flash("生效时间格式不正确。", "error")
        elif form_data["effective_to"] and effective_to is None:
            flash("失效时间格式不正确。", "error")
        elif effective_to is not None and effective_to <= effective_from:
            flash("失效时间必须晚于生效时间。", "error")
        elif not 1 <= meter_order <= 99:
            flash("计量通道请输入 1 到 99。", "error")
        elif form_data["status"] not in {"0", "1"}:
            flash("关系状态不正确。", "error")
        else:
            try:
                with get_connection() as connection:
                    with connection.cursor() as cursor:
                        overlap = (
                            form_data["status"] == "1"
                            and relation_overlap_count(
                                cursor,
                                int(form_data["inout_id"]),
                                meter_order,
                                effective_from,
                                effective_to,
                                rel_id,
                            )
                            > 0
                        )
                        if overlap:
                            flash(
                                f"第 {meter_order} 计量通道在该时段已有有效仪表关系。"
                                "请调整生效或失效时间。",
                                "error",
                            )
                        else:
                            cursor.execute(
                                """
                                UPDATE PM_INOUT_METER_REL
                                   SET INOUT_ID=:inout_id, POINT_ID=:point_id,
                                       EFFECTIVE_FROM=:effective_from,
                                       EFFECTIVE_TO=:effective_to,
                                       METER_ORDER=:meter_order, STATUS=:status
                                 WHERE REL_ID=:rel_id
                                """,
                                {
                                    "inout_id": int(form_data["inout_id"]),
                                    "point_id": int(form_data["point_id"]),
                                    "effective_from": effective_from,
                                    "effective_to": effective_to,
                                    "meter_order": meter_order,
                                    "status": int(form_data["status"]),
                                    "rel_id": rel_id,
                                },
                            )
                            if cursor.rowcount == 0:
                                connection.rollback()
                                flash("没有找到指定的仪表关系。", "error")
                                return redirect(url_for("meter_relation_list"))
                            connection.commit()
                            record_operation(
                                "仪表关系",
                                "修改",
                                rel_id,
                                f"修改计量通道 {meter_order} 的有效期",
                            )
                            flash("仪表关系修改成功。", "success")
                            return redirect(
                                url_for(
                                    "meter_relation_list",
                                    inout_id=form_data["inout_id"],
                                )
                            )
            except oracledb.Error as error:
                error_text = oracle_error_text(error)
                record_operation(
                    "仪表关系",
                    "修改",
                    rel_id,
                    "仪表关系修改失败",
                    "FAILED",
                    error_text,
                )
                flash(f"Oracle 修改失败：\n{error_text}", "error")
    return render_template(
        "meter_relation_form.html",
        active_page="inout",
        page_title="修改仪表关系",
        form_description=f"正在修改 REL_ID = {rel_id}",
        submit_label="保存修改",
        form_data=form_data,
        inout_options=inout_options,
        point_options=point_options,
    )


@app.post("/meter-relations/<int:rel_id>/delete")
@login_required
def meter_relation_delete(rel_id):
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT R.INOUT_ID, I.INOUT_CODE, P.POINT_CODE
                    FROM PM_INOUT_METER_REL R
                    JOIN PM_INOUT_POINT I ON I.INOUT_ID=R.INOUT_ID
                    JOIN PM_MEASURE_POINT P ON P.POINT_ID=R.POINT_ID
                    WHERE R.REL_ID=:rel_id
                    """,
                    {"rel_id": rel_id},
                )
                relation = cursor.fetchone()
                if relation is None:
                    flash("没有找到指定的仪表关系。", "error")
                    return redirect(url_for("meter_relation_list"))
                cursor.execute(
                    "SELECT COUNT(*) FROM PM_SHIFT_READING WHERE REL_ID=:rel_id",
                    {"rel_id": rel_id},
                )
                reading_count = cursor.fetchone()[0]
                if reading_count > 0:
                    flash(
                        f"该关系已有 {reading_count} 条班量读数，不能删除。"
                        "请设置失效时间或停用关系。",
                        "error",
                    )
                    return redirect(
                        url_for("meter_relation_list", inout_id=relation[0])
                    )
                cursor.execute(
                    "DELETE FROM PM_INOUT_METER_REL WHERE REL_ID=:rel_id",
                    {"rel_id": rel_id},
                )
            connection.commit()
        record_operation(
            "仪表关系",
            "删除",
            rel_id,
            f"删除 {relation[1]} 与 {relation[2]} 的关系",
        )
        flash("仪表关系已删除。", "success")
        return redirect(url_for("meter_relation_list", inout_id=relation[0]))
    except oracledb.Error as error:
        flash(f"Oracle 删除失败：\n{oracle_error_text(error)}", "error")
        return redirect(url_for("meter_relation_list"))


@app.get("/shifts")
@login_required
def shift_list():
    shifts = []
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    SELECT
                        S.SHIFT_ID, S.SHIFT_CODE, S.SHIFT_NAME,
                        S.START_TIME, S.END_TIME, S.STATUS, S.CREATE_TIME,
                        COUNT(SR.READING_ID) AS READING_COUNT,
                        NVL(SUM(
                            CASE WHEN I.DIRECTION='IN' THEN SR.SHIFT_QUANTITY ELSE 0 END
                        ), 0) AS IN_QUANTITY,
                        NVL(SUM(
                            CASE WHEN I.DIRECTION='OUT' THEN SR.SHIFT_QUANTITY ELSE 0 END
                        ), 0) AS OUT_QUANTITY
                    FROM PM_SHIFT S
                    LEFT JOIN PM_SHIFT_READING SR ON SR.SHIFT_ID=S.SHIFT_ID
                    LEFT JOIN PM_INOUT_METER_REL R ON R.REL_ID=SR.REL_ID
                    LEFT JOIN PM_INOUT_POINT I ON I.INOUT_ID=R.INOUT_ID
                    GROUP BY
                        S.SHIFT_ID, S.SHIFT_CODE, S.SHIFT_NAME,
                        S.START_TIME, S.END_TIME, S.STATUS, S.CREATE_TIME
                    ORDER BY S.START_TIME DESC, S.SHIFT_ID DESC
                    """)
                shifts = [
                    {
                        "shift_id": row[0],
                        "shift_code": row[1],
                        "shift_name": row[2],
                        "start_time": row[3],
                        "end_time": row[4],
                        "status": row[5],
                        "create_time": row[6],
                        "reading_count": row[7],
                        "in_quantity": row[8],
                        "out_quantity": row[9],
                    }
                    for row in cursor
                ]
    except oracledb.Error as error:
        flash(f"Oracle 查询失败：\n{oracle_error_text(error)}", "error")
    return render_template(
        "shifts.html",
        active_page="shifts",
        shifts=shifts,
    )


@app.route("/shifts/new", methods=["GET", "POST"])
@login_required
def shift_create():
    today = datetime.now().replace(second=0, microsecond=0)
    start_default = today.replace(hour=8, minute=0)
    end_default = today.replace(hour=14, minute=0)
    form_data = {
        "shift_code": f"{today:%Y%m%d}-DAY",
        "shift_name": "白班",
        "start_time": start_default.strftime("%Y-%m-%dT%H:%M"),
        "end_time": end_default.strftime("%Y-%m-%dT%H:%M"),
        "status": "1",
    }
    if request.method == "POST":
        form_data = {
            "shift_code": request.form.get("shift_code", "").strip().upper(),
            "shift_name": request.form.get("shift_name", "").strip(),
            "start_time": request.form.get("start_time", "").strip(),
            "end_time": request.form.get("end_time", "").strip(),
            "status": request.form.get("status", "1"),
        }
        start_time = parse_local_datetime(form_data["start_time"])
        end_time = parse_local_datetime(form_data["end_time"])
        if not form_data["shift_code"]:
            flash("请输入班次编码。", "error")
        elif not form_data["shift_name"]:
            flash("请输入班次名称。", "error")
        elif start_time is None or end_time is None:
            flash("班次开始或结束时间格式不正确。", "error")
        elif end_time <= start_time:
            flash("班次结束时间必须晚于开始时间。", "error")
        elif form_data["status"] not in {"0", "1"}:
            flash("班次状态不正确。", "error")
        else:
            try:
                with get_connection() as connection:
                    with connection.cursor() as cursor:
                        overlap = (
                            form_data["status"] == "1"
                            and shift_overlap_count(cursor, start_time, end_time) > 0
                        )
                        if overlap:
                            flash(
                                "该时间段与已有启用班次重叠。"
                                "请检查班次边界，避免同一时段重复计算。",
                                "error",
                            )
                        else:
                            cursor.execute(
                                """
                                INSERT INTO PM_SHIFT (
                                    SHIFT_ID, SHIFT_CODE, SHIFT_NAME,
                                    START_TIME, END_TIME, STATUS, CREATE_TIME
                                ) VALUES (
                                    PM_SHIFT_SEQ.NEXTVAL, :shift_code, :shift_name,
                                    :start_time, :end_time, :status, SYSDATE
                                )
                                """,
                                {
                                    "shift_code": form_data["shift_code"],
                                    "shift_name": form_data["shift_name"],
                                    "start_time": start_time,
                                    "end_time": end_time,
                                    "status": int(form_data["status"]),
                                },
                            )
                            connection.commit()
                            record_operation(
                                "班次管理",
                                "新增",
                                form_data["shift_code"],
                                f"{form_data['start_time']} 至 {form_data['end_time']}",
                            )
                            flash("班次保存成功。", "success")
                            return redirect(url_for("shift_list"))
            except oracledb.Error as error:
                error_text = oracle_error_text(error)
                record_operation(
                    "班次管理",
                    "新增",
                    form_data["shift_code"],
                    "班次新增失败",
                    "FAILED",
                    error_text,
                )
                flash(f"Oracle 保存失败：\n{error_text}", "error")
    return render_template(
        "shift_form.html",
        active_page="shifts",
        page_title="新增班次",
        form_description="班次时间不能与已有启用班次重叠",
        submit_label="保存班次",
        form_data=form_data,
    )


@app.route("/shifts/<int:shift_id>/edit", methods=["GET", "POST"])
@login_required
def shift_edit(shift_id):
    if request.method == "GET":
        try:
            with get_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT SHIFT_CODE, SHIFT_NAME, START_TIME, END_TIME, STATUS
                        FROM PM_SHIFT WHERE SHIFT_ID=:shift_id
                        """,
                        {"shift_id": shift_id},
                    )
                    shift = cursor.fetchone()
            if shift is None:
                flash("没有找到指定班次。", "error")
                return redirect(url_for("shift_list"))
            form_data = {
                "shift_code": shift[0],
                "shift_name": shift[1],
                "start_time": shift[2].strftime("%Y-%m-%dT%H:%M"),
                "end_time": shift[3].strftime("%Y-%m-%dT%H:%M"),
                "status": str(shift[4]),
            }
        except oracledb.Error as error:
            flash(f"Oracle 查询失败：\n{oracle_error_text(error)}", "error")
            return redirect(url_for("shift_list"))
    else:
        form_data = {
            "shift_code": request.form.get("shift_code", "").strip().upper(),
            "shift_name": request.form.get("shift_name", "").strip(),
            "start_time": request.form.get("start_time", "").strip(),
            "end_time": request.form.get("end_time", "").strip(),
            "status": request.form.get("status", "1"),
        }
        start_time = parse_local_datetime(form_data["start_time"])
        end_time = parse_local_datetime(form_data["end_time"])
        if not form_data["shift_code"] or not form_data["shift_name"]:
            flash("班次编码和名称不能为空。", "error")
        elif start_time is None or end_time is None:
            flash("班次时间格式不正确。", "error")
        elif end_time <= start_time:
            flash("班次结束时间必须晚于开始时间。", "error")
        elif form_data["status"] not in {"0", "1"}:
            flash("班次状态不正确。", "error")
        else:
            try:
                with get_connection() as connection:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT COUNT(*) FROM PM_SHIFT_READING WHERE SHIFT_ID=:shift_id",
                            {"shift_id": shift_id},
                        )
                        reading_count = cursor.fetchone()[0]
                        if reading_count > 0:
                            cursor.execute(
                                "SELECT START_TIME, END_TIME FROM PM_SHIFT WHERE SHIFT_ID=:shift_id",
                                {"shift_id": shift_id},
                            )
                            old_period = cursor.fetchone()
                        else:
                            old_period = None
                        period_changed = old_period is not None and (
                            old_period[0] != start_time or old_period[1] != end_time
                        )
                        overlap = (
                            form_data["status"] == "1"
                            and shift_overlap_count(
                                cursor,
                                start_time,
                                end_time,
                                shift_id,
                            )
                            > 0
                        )
                        if period_changed:
                            flash(
                                "该班次已有表底读数，不能修改起止时间。"
                                "请先清除班量数据。",
                                "error",
                            )
                        elif overlap:
                            flash("该时间段与已有启用班次重叠。", "error")
                        else:
                            cursor.execute(
                                """
                                UPDATE PM_SHIFT
                                   SET SHIFT_CODE=:shift_code, SHIFT_NAME=:shift_name,
                                       START_TIME=:start_time, END_TIME=:end_time,
                                       STATUS=:status
                                 WHERE SHIFT_ID=:shift_id
                                """,
                                {
                                    "shift_code": form_data["shift_code"],
                                    "shift_name": form_data["shift_name"],
                                    "start_time": start_time,
                                    "end_time": end_time,
                                    "status": int(form_data["status"]),
                                    "shift_id": shift_id,
                                },
                            )
                            if cursor.rowcount == 0:
                                connection.rollback()
                                flash("没有找到指定班次。", "error")
                                return redirect(url_for("shift_list"))
                            connection.commit()
                            record_operation(
                                "班次管理",
                                "修改",
                                form_data["shift_code"],
                                f"修改班次：{form_data['shift_name']}",
                            )
                            flash("班次修改成功。", "success")
                            return redirect(url_for("shift_list"))
            except oracledb.Error as error:
                error_text = oracle_error_text(error)
                record_operation(
                    "班次管理",
                    "修改",
                    shift_id,
                    "班次修改失败",
                    "FAILED",
                    error_text,
                )
                flash(f"Oracle 修改失败：\n{error_text}", "error")
    return render_template(
        "shift_form.html",
        active_page="shifts",
        page_title="修改班次",
        form_description=f"正在修改 SHIFT_ID = {shift_id}",
        submit_label="保存修改",
        form_data=form_data,
    )


@app.post("/shifts/<int:shift_id>/delete")
@login_required
def shift_delete(shift_id):
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT SHIFT_CODE, SHIFT_NAME FROM PM_SHIFT WHERE SHIFT_ID=:id",
                    {"id": shift_id},
                )
                shift = cursor.fetchone()
                if shift is None:
                    flash("没有找到指定班次。", "error")
                    return redirect(url_for("shift_list"))
                cursor.execute(
                    "SELECT COUNT(*) FROM PM_SHIFT_READING WHERE SHIFT_ID=:id",
                    {"id": shift_id},
                )
                reading_count = cursor.fetchone()[0]
                if reading_count > 0:
                    flash(
                        f"该班次已有 {reading_count} 条班量记录，不能删除。"
                        "可先进入班量页面清除读数。",
                        "error",
                    )
                    return redirect(url_for("shift_list"))
                cursor.execute(
                    "DELETE FROM PM_SHIFT WHERE SHIFT_ID=:id", {"id": shift_id}
                )
            connection.commit()
        record_operation("班次管理", "删除", shift[0], f"删除班次：{shift[1]}")
        flash(f"班次“{shift[1]}”已删除。", "success")
    except oracledb.Error as error:
        flash(f"Oracle 删除失败：\n{oracle_error_text(error)}", "error")
    return redirect(url_for("shift_list"))


@app.get("/shifts/<int:shift_id>/readings")
@login_required
def shift_reading_list(shift_id):
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT SHIFT_ID, SHIFT_CODE, SHIFT_NAME, START_TIME, END_TIME, STATUS
                    FROM PM_SHIFT WHERE SHIFT_ID=:shift_id
                    """,
                    {"shift_id": shift_id},
                )
                row = cursor.fetchone()
                if row is None:
                    flash("没有找到指定班次。", "error")
                    return redirect(url_for("shift_list"))
                shift = {
                    "shift_id": row[0],
                    "shift_code": row[1],
                    "shift_name": row[2],
                    "start_time": row[3],
                    "end_time": row[4],
                    "status": row[5],
                }
                cursor.execute(
                    """
                    SELECT
                        R.REL_ID, R.METER_ORDER,
                        I.INOUT_CODE, I.INOUT_NAME, I.DIRECTION, I.MATERIAL_NAME,
                        P.POINT_CODE, P.POINT_NAME, P.TAG_NAME, P.DATA_UNIT,
                        U.UNIT_CODE, U.UNIT_NAME, A.AREA_NAME,
                        SR.READING_ID, SR.PREVIOUS_READING, SR.END_READING,
                        SR.SHIFT_QUANTITY, SR.DATA_STATUS,
                        (
                            SELECT MAX(SR2.END_READING) KEEP (
                                DENSE_RANK LAST ORDER BY S2.END_TIME, SR2.READING_ID
                            )
                            FROM PM_SHIFT_READING SR2
                            JOIN PM_SHIFT S2 ON S2.SHIFT_ID=SR2.SHIFT_ID
                            WHERE SR2.REL_ID=R.REL_ID
                              AND S2.END_TIME <= :shift_start
                        ) AS SUGGESTED_PREVIOUS
                    FROM PM_INOUT_METER_REL R
                    JOIN PM_INOUT_POINT I ON I.INOUT_ID=R.INOUT_ID
                    JOIN PM_MEASURE_POINT P ON P.POINT_ID=R.POINT_ID
                    JOIN PM_UNIT U ON U.UNIT_ID=P.UNIT_ID
                    JOIN PM_AREA A ON A.AREA_ID=I.AREA_ID
                    LEFT JOIN PM_SHIFT_READING SR
                      ON SR.REL_ID=R.REL_ID AND SR.SHIFT_ID=:shift_id
                    WHERE R.STATUS=1 AND I.STATUS=1 AND P.STATUS=1
                      AND U.STATUS=1 AND A.STATUS=1
                      AND R.EFFECTIVE_FROM < :shift_end
                      AND (R.EFFECTIVE_TO IS NULL OR R.EFFECTIVE_TO > :shift_start)
                    ORDER BY I.INOUT_CODE, R.METER_ORDER
                    """,
                    {
                        "shift_id": shift_id,
                        "shift_start": shift["start_time"],
                        "shift_end": shift["end_time"],
                    },
                )
                meters = [
                    {
                        "rel_id": item[0],
                        "meter_order": item[1],
                        "inout_code": item[2],
                        "inout_name": item[3],
                        "direction": item[4],
                        "material_name": item[5],
                        "point_code": item[6],
                        "point_name": item[7],
                        "tag_name": item[8],
                        "data_unit": item[9],
                        "unit_code": item[10],
                        "unit_name": item[11],
                        "area_name": item[12],
                        "reading_id": item[13],
                        "previous_reading": item[14],
                        "end_reading": item[15],
                        "shift_quantity": item[16],
                        "data_status": item[17],
                        "suggested_previous": item[18],
                    }
                    for item in cursor
                ]
                cursor.execute(
                    """
                    SELECT
                        COUNT(*) AS TOTAL_COUNT,
                        SUM(CASE WHEN R.STATUS=0 OR I.STATUS=0 OR P.STATUS=0
                                      OR U.STATUS=0 OR A.STATUS=0 THEN 1 ELSE 0 END),
                        SUM(CASE WHEN R.STATUS=1 AND I.STATUS=1 AND P.STATUS=1
                                      AND U.STATUS=1 AND A.STATUS=1
                                      AND NOT (
                                          R.EFFECTIVE_FROM < :shift_end
                                          AND (R.EFFECTIVE_TO IS NULL OR R.EFFECTIVE_TO > :shift_start)
                                      ) THEN 1 ELSE 0 END)
                    FROM PM_INOUT_METER_REL R
                    JOIN PM_INOUT_POINT I ON I.INOUT_ID=R.INOUT_ID
                    JOIN PM_MEASURE_POINT P ON P.POINT_ID=R.POINT_ID
                    JOIN PM_UNIT U ON U.UNIT_ID=P.UNIT_ID
                    JOIN PM_AREA A ON A.AREA_ID=I.AREA_ID
                    """,
                    {
                        "shift_start": shift["start_time"],
                        "shift_end": shift["end_time"],
                    },
                )
                diagnostics_row = cursor.fetchone()
                diagnostics = {
                    "total": diagnostics_row[0] or 0,
                    "inactive": diagnostics_row[1] or 0,
                    "time_mismatch": diagnostics_row[2] or 0,
                    "eligible": len(meters),
                }
    except oracledb.Error as error:
        flash(f"Oracle 班量查询失败：\n{oracle_error_text(error)}", "error")
        return redirect(url_for("shift_list"))

    in_total = sum(
        (meter["shift_quantity"] or 0) for meter in meters if meter["direction"] == "IN"
    )
    out_total = sum(
        (meter["shift_quantity"] or 0)
        for meter in meters
        if meter["direction"] == "OUT"
    )
    return render_template(
        "shift_readings.html",
        active_page="shifts",
        shift=shift,
        meters=meters,
        diagnostics=diagnostics,
        in_total=in_total,
        out_total=out_total,
    )


@app.post("/shifts/<int:shift_id>/readings/<int:rel_id>/save")
@login_required
def shift_reading_save(shift_id, rel_id):
    previous_text = request.form.get("previous_reading", "").strip()
    end_text = request.form.get("end_reading", "").strip()
    data_status = request.form.get("data_status", "1")
    try:
        previous_reading = Decimal(previous_text)
        end_reading = Decimal(end_text)
        values_valid = previous_reading.is_finite() and end_reading.is_finite()
    except (InvalidOperation, ValueError):
        values_valid = False
        previous_reading = end_reading = None
    if not values_valid:
        flash("请输入有效的期初和期末表底数。", "error")
        return redirect(url_for("shift_reading_list", shift_id=shift_id))
    if end_reading < previous_reading:
        flash(
            "期末表底不能小于期初表底。若仪表发生回零，请先标记异常并核实。",
            "error",
        )
        return redirect(url_for("shift_reading_list", shift_id=shift_id))
    if data_status not in {"0", "1"}:
        flash("数据状态不正确。", "error")
        return redirect(url_for("shift_reading_list", shift_id=shift_id))
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT I.INOUT_CODE, P.POINT_CODE
                    FROM PM_SHIFT S
                    JOIN PM_INOUT_METER_REL R ON R.REL_ID=:rel_id
                    JOIN PM_INOUT_POINT I ON I.INOUT_ID=R.INOUT_ID
                    JOIN PM_MEASURE_POINT P ON P.POINT_ID=R.POINT_ID
                    JOIN PM_UNIT U ON U.UNIT_ID=P.UNIT_ID
                    JOIN PM_AREA A ON A.AREA_ID=I.AREA_ID
                    WHERE S.SHIFT_ID=:shift_id
                      AND S.STATUS=1 AND R.STATUS=1 AND I.STATUS=1
                      AND P.STATUS=1 AND U.STATUS=1 AND A.STATUS=1
                      AND R.EFFECTIVE_FROM < S.END_TIME
                      AND (R.EFFECTIVE_TO IS NULL OR R.EFFECTIVE_TO > S.START_TIME)
                    """,
                    {"rel_id": rel_id, "shift_id": shift_id},
                )
                eligible = cursor.fetchone()
                if eligible is None:
                    flash(
                        "该仪表关系在本班次内无效。请检查状态和有效期。",
                        "error",
                    )
                    return redirect(url_for("shift_reading_list", shift_id=shift_id))
                shift_quantity = end_reading - previous_reading
                cursor.execute(
                    """
                    UPDATE PM_SHIFT_READING
                       SET PREVIOUS_READING=:previous_reading,
                           END_READING=:end_reading,
                           SHIFT_QUANTITY=:shift_quantity,
                           DATA_STATUS=:data_status,
                           CREATE_USER=:create_user,
                           UPDATE_TIME=SYSDATE
                     WHERE SHIFT_ID=:shift_id AND REL_ID=:rel_id
                    """,
                    {
                        "previous_reading": previous_reading,
                        "end_reading": end_reading,
                        "shift_quantity": shift_quantity,
                        "data_status": int(data_status),
                        "create_user": session.get("username"),
                        "shift_id": shift_id,
                        "rel_id": rel_id,
                    },
                )
                if cursor.rowcount == 0:
                    cursor.execute(
                        """
                        INSERT INTO PM_SHIFT_READING (
                            READING_ID, SHIFT_ID, REL_ID,
                            PREVIOUS_READING, END_READING, SHIFT_QUANTITY,
                            DATA_STATUS, CREATE_USER, CREATE_TIME
                        ) VALUES (
                            PM_SHIFT_READING_SEQ.NEXTVAL, :shift_id, :rel_id,
                            :previous_reading, :end_reading, :shift_quantity,
                            :data_status, :create_user, SYSDATE
                        )
                        """,
                        {
                            "shift_id": shift_id,
                            "rel_id": rel_id,
                            "previous_reading": previous_reading,
                            "end_reading": end_reading,
                            "shift_quantity": shift_quantity,
                            "data_status": int(data_status),
                            "create_user": session.get("username"),
                        },
                    )
            connection.commit()
        record_operation(
            "班量管理",
            "录入",
            f"{shift_id}/{rel_id}",
            f"{eligible[0]} / {eligible[1]} 班量 = {shift_quantity}",
        )
        flash(f"班量保存成功：{shift_quantity}", "success")
    except oracledb.Error as error:
        error_text = oracle_error_text(error)
        record_operation(
            "班量管理",
            "录入",
            f"{shift_id}/{rel_id}",
            "班量保存失败",
            "FAILED",
            error_text,
        )
        flash(f"Oracle 保存失败：\n{error_text}", "error")
    return redirect(url_for("shift_reading_list", shift_id=shift_id))


@app.post("/shifts/<int:shift_id>/readings/<int:rel_id>/delete")
@login_required
def shift_reading_delete(shift_id, rel_id):
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    DELETE FROM PM_SHIFT_READING
                    WHERE SHIFT_ID=:shift_id AND REL_ID=:rel_id
                    """,
                    {"shift_id": shift_id, "rel_id": rel_id},
                )
                deleted_rows = cursor.rowcount
            connection.commit()
        if deleted_rows:
            record_operation(
                "班量管理",
                "清除",
                f"{shift_id}/{rel_id}",
                "清除班次表底与班量",
            )
            flash("该仪表的班量记录已清除。", "success")
        else:
            flash("没有找到可清除的班量记录。", "warning")
    except oracledb.Error as error:
        flash(f"Oracle 删除失败：\n{oracle_error_text(error)}", "error")
    return redirect(url_for("shift_reading_list", shift_id=shift_id))


@app.route("/lab", methods=["GET", "POST"])
@login_required
def database_lab():
    form_data = {
        "unit_code": "LAB_ERR_001",
        "unit_name": "触发器异常实验",
        "area_name": "不存在的界区",
    }
    lab_error = None

    if request.method == "POST":
        form_data = {
            "unit_code": request.form.get(
                "unit_code",
                "LAB_ERR_001",
            )
            .strip()
            .upper(),
            "unit_name": request.form.get(
                "unit_name",
                "触发器异常实验",
            ).strip(),
            "area_name": request.form.get(
                "area_name",
                "不存在的界区",
            ).strip(),
        }

        try:
            with get_connection() as connection:
                try:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            """
                            INSERT INTO PM_UNIT (
                                UNIT_ID,
                                UNIT_CODE,
                                UNIT_NAME,
                                AREA_NAME,
                                STATUS,
                                CREATE_TIME
                            )
                            VALUES (
                                PM_UNIT_SEQ.NEXTVAL,
                                :unit_code,
                                :unit_name,
                                :area_name,
                                1,
                                SYSDATE
                            )
                            """,
                            form_data,
                        )
                    connection.rollback()
                    flash(
                        "本次写入未产生异常，测试数据已回滚。",
                        "warning",
                    )

                except oracledb.Error as error:
                    connection.rollback()
                    lab_error = oracle_error_text(error)

                    if "ORA-01403" in lab_error and "ORA-04088" in lab_error:
                        flash(
                            "故障实验成功：触发器返回了预期异常。",
                            "success",
                        )
                    else:
                        flash(
                            "Oracle 返回了异常，请查看原始信息。",
                            "warning",
                        )

        except oracledb.Error as error:
            lab_error = oracle_error_text(error)
            flash("数据库连接失败。", "error")

    trigger = None
    compile_errors = []

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    SELECT
                        T.TRIGGER_NAME,
                        T.STATUS,
                        T.TRIGGERING_EVENT,
                        T.TRIGGER_TYPE,
                        O.STATUS
                    FROM USER_TRIGGERS T
                    JOIN USER_OBJECTS O
                      ON O.OBJECT_NAME = T.TRIGGER_NAME
                     AND O.OBJECT_TYPE = 'TRIGGER'
                    WHERE T.TRIGGER_NAME = 'PM_UNIT_TR_NEW'
                    """)
                row = cursor.fetchone()
                if row:
                    trigger = {
                        "name": row[0],
                        "enabled_status": row[1],
                        "event": row[2],
                        "type": row[3],
                        "object_status": row[4],
                    }

                cursor.execute("""
                    SELECT LINE, POSITION, TEXT
                    FROM USER_ERRORS
                    WHERE NAME = 'PM_UNIT_TR_NEW'
                    ORDER BY SEQUENCE
                    """)
                compile_errors = [
                    {
                        "line": row[0],
                        "position": row[1],
                        "text": row[2],
                    }
                    for row in cursor
                ]

    except oracledb.Error as error:
        flash(
            f"触发器状态查询失败：\n{oracle_error_text(error)}",
            "error",
        )

    return render_template(
        "lab.html",
        active_page="lab",
        trigger=trigger,
        compile_errors=compile_errors,
        form_data=form_data,
        lab_error=lab_error,
    )


@app.route("/ai-assistant")
@login_required
def ai_assistant():
    return render_template("ai_assistant.html", active_page="ai_assistant")


@app.post("/logout")
@login_required
def logout():
    session.clear()
    return redirect(url_for("login"))


if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=5001,
        debug=True,
    )
