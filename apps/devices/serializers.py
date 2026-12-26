from rest_framework import serializers

from .models import Device


class DeviceSerializer(serializers.ModelSerializer):
    deleted = serializers.SerializerMethodField()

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
            "deleted",
        ]
        read_only_fields = fields

    def get_deleted(self, device):
        return device.deleted_at is not None


class DeviceCommandSerializer(serializers.Serializer):
    on = serializers.BooleanField()
