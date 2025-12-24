import os
import django
import sys
from django.db.models import Q

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "gistandard.settings")
django.setup()

from django.contrib.auth import get_user_model

User = get_user_model()

try:
    admin_user = User.objects.get(username='admin')
    print(f"Admin ID: {admin_user.id}")
    
    # Simulate the query
    engineers = User.objects.filter(Q(department__title='技术部') | Q(id=admin_user.id))
    
    print(f"Engineers count: {engineers.count()}")
    
    found = False
    for u in engineers:
        # print(f"Engineer: {u.name} (ID: {u.id})")
        if u.id == admin_user.id:
            found = True
            print(f"Found Admin in list: {u.name} (ID: {u.id})")
            
    if not found:
        print("Admin NOT found in engineers list!")

except Exception as e:
    print(f"Error: {e}")
