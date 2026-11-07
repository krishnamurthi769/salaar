from __future__ import annotations

from rest_framework import serializers

from apps.organisations.models import Membership, Organization


class OrganizationSerializer(serializers.ModelSerializer):
    role = serializers.SerializerMethodField()

    class Meta:
        model = Organization
        fields = ("id", "name", "slug", "business_type", "location", "role", "created_at", "updated_at")
        read_only_fields = ("id", "slug", "role", "created_at", "updated_at")

    def get_role(self, obj) -> str | None:
        request = self.context.get("request")
        if request and request.user.is_authenticated:
            return obj.role_of(request.user)
        return None


class OrganizationCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Organization
        fields = ("name", "business_type", "location")

    def create(self, validated_data):
        user = self.context["request"].user
        org = Organization.objects.create(**validated_data)
        Membership.objects.create(organization=org, user=user, role=Organization.Role.OWNER)
        return org


class MembershipSerializer(serializers.ModelSerializer):
    user_email = serializers.EmailField(source="user.email", read_only=True)
    user_name = serializers.CharField(source="user.full_name", read_only=True)

    class Meta:
        model = Membership
        fields = ("id", "user_email", "user_name", "role", "created_at")
        read_only_fields = ("id", "created_at")
