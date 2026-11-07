from rest_framework import serializers

from apps.billing.models import Plan


class PlanSerializer(serializers.ModelSerializer):
    price_display = serializers.SerializerMethodField()

    class Meta:
        model = Plan
        fields = ("code", "name", "price_inr", "price_display", "token_quota",
                  "features", "rate_limit_per_min", "sort_order")

    def get_price_display(self, obj) -> str:
        return "Free" if obj.price_inr <= 0 else f"₹{obj.price_inr}/month"


class CheckoutSerializer(serializers.Serializer):
    plan_code = serializers.CharField(max_length=32)
    idempotency_key = serializers.CharField(max_length=128)


class UsageSerializer(serializers.Serializer):
    """Read-only shape; assembled in the view."""
    plan = serializers.DictField()
    balance = serializers.IntegerField()
    statement = serializers.ListField()
