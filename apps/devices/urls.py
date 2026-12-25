from django.urls import path

from .views import DeviceCommandView, DeviceListView

urlpatterns = [
    path("", DeviceListView.as_view(), name="device-list"),
    path("<int:pk>/command/", DeviceCommandView.as_view(), name="device-command"),
]
