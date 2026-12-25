from rest_framework import serializers

from .models import Device


class DeviceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Device
        fields = [
            "id",
            "external_id",
            "name",
            "category",
            "is_online",
            "is_on",
            "last_synced_at",
        ]
        read_only_fields = fields


class DeviceCommandSerializer(serializers.Serializer):
    on = serializers.BooleanField()
