import os
import django
import sys

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "gistandard.settings")
django.setup()

from django.contrib.auth import get_user_model
from rbac.models import Role

User = get_user_model()

try:
    role = Role.objects.get(title='审批')
    admin_user = User.objects.get(username='admin')
    
    approvers = role.userprofile_set.all() | User.objects.filter(id=admin_user.id)
    
    print(f"Admin User ID: {admin_user.id}")
    print(f"Role '审批' count: {role.userprofile_set.count()}")
    print(f"Combined Approvers count: {approvers.count()}")
    
    found = False
    for u in approvers:
        # print(f"Approver: {u.name} (ID: {u.id})")
        if u.id == admin_user.id:
            found = True
            print(f"Found Admin in list: {u.name} (ID: {u.id})")
            
    if not found:
        print("Admin NOT found in combined list!")

except Exception as e:
    print(f"Error: {e}")
