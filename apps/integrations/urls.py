from django.urls import path

from .views import TuyaAuthorizeView, TuyaCallbackView, TuyaSyncView

urlpatterns = [
    path("tuya/authorize/", TuyaAuthorizeView.as_view(), name="tuya-authorize"),
    path("tuya/callback/", TuyaCallbackView.as_view(), name="tuya-callback"),
    path("tuya/sync/", TuyaSyncView.as_view(), name="tuya-sync"),
]
