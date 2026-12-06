
import streamlit as st
import pyodbc
import pandas as pd
from datetime import datetime

# =========================================================
# PAGE CONFIGURATION
# =========================================================

st.set_page_config(
    page_title="SQL Transaction Log Manager",
    page_icon="🗄️",
    layout="wide"
)

st.markdown("""
<style>
.main {
    background-color: #0e1117;
}
.block-container {
    padding-top: 1.5rem;
}
[data-testid="stMetric"] {
    background: rgba(100, 120, 150, 0.10);
    padding: 15px;
    border-radius: 10px;
    border: 1px solid rgba(150,150,150,0.15);
}
</style>
""", unsafe_allow_html=True)

st.title("🗄️ SQL Transaction Log Manager")
st.caption("Advanced DBA Dashboard | SQL Server 2019")

# =========================================================
# SESSION STATE
# =========================================================

defaults = {
    "sql_conn": None,
    "connected_server": "",
    "shrink_history": [],
    "last_report": None
}

for key, value in defaults.items():
    if key not in st.session_state:
        st.session_state[key] = value


# =========================================================
# HELPER FUNCTIONS
# =========================================================

def quote_identifier(value):
    return "[" + str(value).replace("]", "]]") + "]"


def connect_sql(
    server,
    driver,
    auth,
    username,
    password,
    encrypt,
    trust_cert,
    timeout
):
    parts = [
        f"DRIVER={{{driver}}}",
        f"SERVER={server}",
        "DATABASE=master",
        f"Encrypt={'yes' if encrypt else 'no'}",
        f"TrustServerCertificate={'yes' if trust_cert else 'no'}",
        f"Connection Timeout={int(timeout)}"
    ]

    if auth == "Windows Authentication":
        parts.append("Trusted_Connection=yes")
    else:
        parts.append(f"UID={username}")
        parts.append(f"PWD={password}")

    # IMPORTANT:
    # Autocommit prevents DBCC SHRINKFILE from running
    # inside an explicit user transaction.

    connection = pyodbc.connect(
        ";".join(parts) + ";",
        timeout=int(timeout),
        autocommit=True
    )

    return connection


def get_inventory(conn):

    sql = """
    SELECT
        d.name AS database_name,
        d.state_desc,
        d.recovery_model_desc,
        d.log_reuse_wait_desc,
        mf.name AS logical_file_name,
        mf.physical_name,

        CAST(
            mf.size * 8.0 / 1024
            AS DECIMAL(18,2)
        ) AS file_size_mb,

        CAST(
            mf.size * 8.0 / 1024 / 1024
            AS DECIMAL(18,3)
        ) AS file_size_gb

    FROM sys.databases d

    INNER JOIN sys.master_files mf
        ON d.database_id = mf.database_id

    WHERE
        mf.type_desc = 'LOG'
        AND d.database_id > 4

    ORDER BY
        d.name,
        mf.name;
    """

    return pd.read_sql_query(sql, conn)


def get_log_space(conn):

    cursor = conn.cursor()

    cursor.execute("DBCC SQLPERF(LOGSPACE)")

    rows = cursor.fetchall()

    result = {}

    for row in rows:

        result[str(row[0])] = {
            "log_size_mb": float(row[1]),
            "log_used_pct": float(row[2])
        }

    return result


def get_file_size(conn, database_name, logical_file_name):

    sql = """
    SELECT
        CAST(size * 8.0 / 1024 AS DECIMAL(18,2))
    FROM sys.master_files
    WHERE
        database_id = DB_ID(?)
        AND name = ?
        AND type_desc = 'LOG';
    """

    cursor = conn.cursor()

    cursor.execute(
        sql,
        database_name,
        logical_file_name
    )

    row = cursor.fetchone()

    if not row:
        raise RuntimeError(
            "Selected transaction log file was not found."
        )

    return float(row[0])


def execute_shrink(
    conn,
    database_name,
    logical_file_name,
    target_mb
):

    # IMPORTANT FIX FOR ERROR 8920

    # Make sure connection is not using manual transactions.
    conn.autocommit = True

    # Do NOT call conn.commit().
    # Do NOT wrap DBCC SHRINKFILE inside BEGIN TRANSACTION.

    safe_database = quote_identifier(database_name)

    safe_logical_name = logical_file_name.replace("'", "''")

    command = f"""
    USE {safe_database};

    DBCC SHRINKFILE
    (
        N'{safe_logical_name}',
        {int(target_mb)}
    );
    """

    cursor = conn.cursor()

    cursor.execute(command)

    # Consume all result sets.
    while cursor.nextset():
        pass

    # No commit required because autocommit is enabled.


# =========================================================
# SIDEBAR CONNECTION
# =========================================================

with st.sidebar:

    st.header("🔌 SQL Server Connection")

    available_drivers = [
        driver
        for driver in pyodbc.drivers()
        if "ODBC Driver" in driver
        and "SQL Server" in driver
    ]

    if not available_drivers:
        available_drivers = [
            driver
            for driver in pyodbc.drivers()
            if "SQL Server" in driver
        ]

    if not available_drivers:
        available_drivers = ["ODBC Driver 17 for SQL Server"]

    driver = st.selectbox(
        "ODBC Driver",
        available_drivers
    )

    server = st.text_input(
        "Server / Instance",
        value="localhost"
    )

    auth = st.radio(
        "Authentication",
        [
            "Windows Authentication",
            "SQL Server Authentication"
        ]
    )

    username = ""
    password = ""

    if auth == "SQL Server Authentication":

        username = st.text_input("Username")

        password = st.text_input(
            "Password",
            type="password"
        )

    encrypt = st.checkbox(
        "Encrypt Connection",
        value=False
    )

    trust_cert = st.checkbox(
        "Trust Server Certificate",
        value=True
    )

    timeout = st.number_input(
        "Connection Timeout",
        min_value=5,
        max_value=120,
        value=15
    )

    connect_button = st.button(
        "🔗 Connect / Refresh",
        type="primary",
        use_container_width=True
    )

    disconnect_button = st.button(
        "Disconnect",
        use_container_width=True
    )


# =========================================================
# CONNECT / DISCONNECT
# =========================================================

if disconnect_button:

    old_conn = st.session_state.sql_conn

    if old_conn is not None:
        try:
            old_conn.close()
        except Exception:
            pass

    st.session_state.sql_conn = None
    st.session_state.connected_server = ""

    st.rerun()


if connect_button:

    try:

        if not server.strip():
            st.error("Please enter SQL Server name.")

        elif (
            auth == "SQL Server Authentication"
            and (not username or not password)
        ):
            st.error("Enter SQL username and password.")

        else:

            new_conn = connect_sql(
                server,
                driver,
                auth,
                username,
                password,
                encrypt,
                trust_cert,
                timeout
            )

            new_conn.cursor().execute("SELECT 1")

            old_conn = st.session_state.sql_conn

            if old_conn is not None:
                try:
                    old_conn.close()
                except Exception:
                    pass

            st.session_state.sql_conn = new_conn
            st.session_state.connected_server = server

            st.success("SQL Server connected successfully!")

            st.rerun()

    except Exception as error:

        st.error(f"Connection Failed: {error}")


# =========================================================
# MAIN DASHBOARD
# =========================================================

conn = st.session_state.sql_conn

if conn is None:

    st.info(
        "Connect to SQL Server using the left-side panel."
    )

    st.markdown("""
    ### Dashboard Features

    - Database-wise transaction log monitoring
    - 5 GB default alert threshold
    - Log file selection
    - Selected log file shrink
    - Previous and current size comparison
    - Shrink history and CSV report
    """)

    st.stop()


# =========================================================
# LOAD INVENTORY
# =========================================================

try:

    inventory = get_inventory(conn)

    log_space = get_log_space(conn)

except Exception as error:

    st.error(f"Inventory Error: {error}")

    st.stop()


# =========================================================
# THRESHOLD
# =========================================================

st.subheader("📊 Transaction Log Monitoring")

threshold = st.number_input(
    "Log File Alert Threshold (GB)",
    min_value=0.1,
    max_value=10000.0,
    value=5.0,
    step=0.5
)

if inventory.empty:

    st.warning("No user database log files found.")

    st.stop()


inventory["used_percent"] = inventory[
    "database_name"
].map(
    lambda db: log_space.get(
        db, {}
    ).get("log_used_pct")
)

inventory["status"] = inventory[
    "file_size_gb"
].apply(
    lambda size:
    "ALERT" if size > threshold else "NORMAL"
)


# =========================================================
# DASHBOARD METRICS
# =========================================================

alerts = inventory[
    inventory["file_size_gb"] > threshold
]

c1, c2, c3, c4 = st.columns(4)

c1.metric(
    "Total Log Files",
    len(inventory)
)

c2.metric(
    "Files Above Threshold",
    len(alerts)
)

c3.metric(
    "Total Log Size",
    f"{inventory['file_size_gb'].sum():.2f} GB"
)

c4.metric(
    "Connected Server",
    st.session_state.connected_server
)


# =========================================================
# LOG FILE INVENTORY
# =========================================================

st.subheader("📁 Transaction Log File Inventory")

display_df = inventory[
    [
        "database_name",
        "logical_file_name",
        "physical_name",
        "file_size_gb",
        "used_percent",
        "log_reuse_wait_desc",
        "status"
    ]
].copy()

display_df.columns = [
    "Database Name",
    "Log File Name",
    "Physical File Path",
    "Log Size (GB)",
    "Used (%)",
    "Log Reuse Wait",
    "Status"
]

st.dataframe(
    display_df,
    use_container_width=True,
    hide_index=True
)


# =========================================================
# SELECT LOG FILE
# =========================================================

st.divider()

st.subheader("🎯 Select Log File for Shrinking")

choices = []

for _, row in inventory.iterrows():

    choices.append(
        f"{row['database_name']} | "
        f"{row['logical_file_name']} | "
        f"{row['file_size_gb']:.3f} GB"
    )


selected = st.selectbox(
    "Select Database and Log File",
    choices
)

selected_index = choices.index(selected)

selected_row = inventory.iloc[selected_index]

db_name = str(selected_row["database_name"])

logical_name = str(selected_row["logical_file_name"])

physical_name = str(selected_row["physical_name"])

current_size_gb = float(
    selected_row["file_size_gb"]
)

db_state = str(selected_row["state_desc"])

recovery_model = str(
    selected_row["recovery_model_desc"]
)

reuse_wait = str(
    selected_row["log_reuse_wait_desc"]
)

used_pct = log_space.get(
    db_name, {}
).get("log_used_pct")


# =========================================================
# SELECTED FILE DETAILS
# =========================================================

st.markdown("### Selected Log File Details")

d1, d2, d3 = st.columns(3)

d1.metric(
    "Database Name",
    db_name
)

d2.metric(
    "Log File Size",
    f"{current_size_gb:.3f} GB"
)

d3.metric(
    "Log Used",
    f"{used_pct:.1f}%"
    if used_pct is not None
    else "Unavailable"
)

st.write(f"**Logical Log File Name:** `{logical_name}`")

st.write(f"**Physical File Path:** `{physical_name}`")

st.write(f"**Database State:** {db_state}")

st.write(f"**Recovery Model:** {recovery_model}")

st.write(f"**Log Reuse Wait:** {reuse_wait}")


# =========================================================
# SHRINK SETTINGS
# =========================================================

st.divider()

st.subheader("🗜️ Shrink Selected Log File")

target_gb = st.number_input(
    "Target Log File Size (GB)",
    min_value=0.1,
    max_value=max(0.1, current_size_gb),
    value=max(0.1, min(2.0, current_size_gb)),
    step=0.1
)

target_mb = max(
    1,
    int(target_gb * 1024)
)


# =========================================================
# WARNINGS
# =========================================================

if db_state != "ONLINE":

    st.error(
        "Database is not ONLINE. Shrink operation disabled."
    )


if recovery_model in ["FULL", "BULK_LOGGED"]:

    st.warning(
        "FULL/BULK_LOGGED recovery detected. "
        "Maintain regular transaction log backups. "
        "This tool will not change the recovery model."
    )


if reuse_wait != "NOTHING":

    st.warning(
        f"Log Reuse Wait: {reuse_wait}. "
        "Resolve the underlying condition before expecting "
        "a successful shrink. For example, LOG_BACKUP may "
        "require a transaction log backup."
    )


if target_gb >= current_size_gb:

    st.info(
        "Target size is equal to or greater than current size. "
        "No shrink operation is necessary."
    )


# =========================================================
# SHRINK APPROVAL
# =========================================================

st.markdown("### Operation Confirmation")

st.write(
    f"""
    **Database:** {db_name}

    **Log File:** {logical_name}

    **Previous Size:** {current_size_gb:.3f} GB

    **Requested Target:** {target_gb:.3f} GB
    """
)

approval = st.checkbox(
    f"I approve shrinking ONLY {logical_name} "
    f"in database {db_name}."
)

shrink_button = st.button(
    "🗜️ SHRINK SELECTED LOG FILE",
    type="primary",
    use_container_width=True,
    disabled=(
        not approval
        or db_state != "ONLINE"
        or target_gb >= current_size_gb
    )
)


# =========================================================
# EXECUTE SHRINK
# =========================================================

if shrink_button:

    try:

        st.info("Executing selected log file shrink...")

        # Read actual size immediately before shrink.
        before_mb = get_file_size(
            conn,
            db_name,
            logical_name
        )

        if before_mb <= target_mb:

            st.warning(
                "Current log file size is already at or "
                "below the requested target. No shrink needed."
            )

        else:

            # Critical fix:
            # Execute DBCC SHRINKFILE outside user transaction.
            execute_shrink(
                conn,
                db_name,
                logical_name,
                target_mb
            )

            # Verify actual size after shrink.
            after_mb = get_file_size(
                conn,
                db_name,
                logical_name
            )

            reduced_mb = max(
                0,
                before_mb - after_mb
            )

            report = {
                "Date Time": datetime.now().strftime(
                    "%Y-%m-%d %H:%M:%S"
                ),
                "Database Name": db_name,
                "Log File Name": logical_name,
                "Physical File Path": physical_name,
                "Previous Size (GB)": round(
                    before_mb / 1024, 3
                ),
                "Current Size (GB)": round(
                    after_mb / 1024, 3
                ),
                "Space Reduced (GB)": round(
                    reduced_mb / 1024, 3
                ),
                "Requested Target (GB)": target_gb
            }

            st.session_state.last_report = report

            st.session_state.shrink_history.insert(
                0,
                report
            )

            st.success(
                "Selected transaction log shrink operation completed!"
            )

            st.rerun()

    except Exception as error:

        st.error(
            f"Shrink Operation Failed: {error}"
        )

        st.info(
            "Check SQL Server permissions, database state, "
            "log reuse wait and transaction log backup status. "
            "No recovery model change was attempted."
        )


# =========================================================
# SHRINK REPORT
# =========================================================

st.divider()

st.subheader("📋 Shrink Operation Report")

if st.session_state.last_report:

    report = st.session_state.last_report

    st.write(
        f"**Database Name:** {report['Database Name']}"
    )

    st.write(
        f"**Log File Name:** {report['Log File Name']}"
    )

    st.write(
        f"**Physical File:** {report['Physical File Path']}"
    )

    r1, r2, r3 = st.columns(3)

    r1.metric(
        "Previous Size",
        f"{report['Previous Size (GB)']:.3f} GB"
    )

    r2.metric(
        "Current Size",
        f"{report['Current Size (GB)']:.3f} GB"
    )

    r3.metric(
        "Space Reduced",
        f"{report['Space Reduced (GB)']:.3f} GB"
    )

else:

    st.info(
        "No shrink operation has been performed in this session."
    )


# =========================================================
# SHRINK HISTORY
# =========================================================

if st.session_state.shrink_history:

    st.subheader("📚 Shrink History")

    history_df = pd.DataFrame(
        st.session_state.shrink_history
    )

    st.dataframe(
        history_df,
        use_container_width=True,
        hide_index=True
    )

    csv_data = history_df.to_csv(
        index=False
    ).encode("utf-8")

    st.download_button(
        "⬇️ Download Shrink Report CSV",
        data=csv_data,
        file_name="SQL_Transaction_Log_Shrink_Report.csv",
        mime="text/csv"
    )


# =========================================================
# FOOTER
# =========================================================

st.divider()

st.caption(
    "SQL Transaction Log Manager | SQL Server 2019 | "
    "Approval-Based Shrink Automation"
)

st.caption(
    "Always maintain valid backups. Shrink results depend "
    "on active VLFs and SQL Server log reuse conditions."
)
