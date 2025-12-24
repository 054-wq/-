import os
import django
import sys

# Ensure the correct settings are used
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "gistandard.settings")
django.setup()

from adm.models import Supplier
from django.db import connection

print(f"Database Host: {connection.settings_dict['HOST']}")
print(f"Database Name: {connection.settings_dict['NAME']}")

if Supplier.objects.count() == 0:
    Supplier.objects.create(
        company="测试分销商",
        address="测试地址",
        linkname="测试联系人",
        phone="123456789",
        desc="自动创建的测试分销商"
    )
    print("Created default supplier: 测试分销商")
else:
    print(f"Suppliers already exist. Count: {Supplier.objects.count()}")
