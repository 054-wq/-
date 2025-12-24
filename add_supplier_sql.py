import sqlite3
import datetime

db_path = "db.sqlite3"

conn = sqlite3.connect(db_path)
cursor = conn.cursor()

# Get table info to confirm column names
cursor.execute("PRAGMA table_info(adm_supplier)")
columns = [info[1] for info in cursor.fetchall()]
print(f"Columns: {columns}")

# Insert data if empty
cursor.execute("SELECT count(*) FROM adm_supplier")
count = cursor.fetchone()[0]

if count == 0:
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    # Assuming standard django column naming
    sql = """
    INSERT INTO adm_supplier (company, address, linkname, phone, status, desc, add_time, belongs_to_id)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """
    # belongs_to_id set to NULL or 1 (if user exists). Let's use NULL to be safe, or 1 if we assume an admin exists.
    # The model allows null for belongs_to (blank=True, null=True). 
    
    # Check if 'status' is boolean (0/1)
    
    try:
        cursor.execute(sql, ("测试分销商", "测试地址", "测试联系人", "123456789", 1, "自动添加", now, None))
        conn.commit()
        print("Successfully inserted default supplier.")
    except Exception as e:
        print(f"Error inserting: {e}")
else:
    print("Supplier table not empty.")

conn.close()
