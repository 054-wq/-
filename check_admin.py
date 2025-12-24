import os
import django
import sys

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "gistandard.settings")
django.setup()

from django.contrib.auth import get_user_model
from personal.models import WorkOrder

User = get_user_model()

# Check admin user
try:
    admin = User.objects.get(username='admin')
    print(f"Admin ID: {admin.id}")
    print(f"Admin Username: {admin.username}")
    print(f"Admin Name: '{admin.name}'")
    print(f"Admin Department: {admin.department}")
    
    if not admin.name:
        print("Admin name is empty!")
except User.DoesNotExist:
    print("User 'admin' does not exist.")

# Check WorkOrder 18 (from screenshot)
try:
    wo = WorkOrder.objects.get(id=18)
    print(f"WorkOrder 18 Status: {wo.status}")
    print(f"WorkOrder 18 Approver: {wo.approver} (ID: {wo.approver_id})")
    print(f"WorkOrder 18 Proposer: {wo.proposer} (ID: {wo.proposer_id})")
    
    if admin:
        print(f"Is Admin == Approver? {admin.id == wo.approver_id}")

except WorkOrder.DoesNotExist:
    print("WorkOrder 18 does not exist.")
