from django.middleware import csrf

def _get_token(request):
    return "NOT_NEEDED"

csrf.get_token = _get_token
csrf.check_token = lambda request: None # 强制校验函数直接返回空（即通过）