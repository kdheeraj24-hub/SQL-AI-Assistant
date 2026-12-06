SQL Transaction Log Manager - Updated UI
=========================================

The dashboard displays Database Name, Log File Name, physical path, log size,
used percentage, log reuse wait and status.

Select a specific database/log-file row using the selection control, review its
details, approve the operation, then click "Shrink Selected Log File".
Only that selected logical log file is passed to DBCC SHRINKFILE.

After execution, the report displays:
- Database name
- Log file name
- Previous size
- Current size (verified from SQL Server)
- Space reduced
- Execution date/time

Install:
  py -m venv .venv
  .venv\Scripts\activate
  pip install -r requirements.txt
  streamlit run app.py

Requires Windows, Python 3.10+, pyodbc, pandas, Streamlit and Microsoft SQL Server ODBC Driver.
Use a SQL account with appropriate permissions. FULL/BULK_LOGGED recovery requires
maintaining the transaction log backup chain. The app never changes recovery model
or runs an automatic log backup.
