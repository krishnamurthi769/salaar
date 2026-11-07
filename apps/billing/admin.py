from django.contrib import admin

from apps.billing.models import Payment, Plan, Subscription, TokenLedger


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "price_inr", "token_quota", "is_active")
    list_filter = ("is_active",)
    search_fields = ("code", "name")


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ("user", "plan", "status", "period_end", "canceled_at")
    list_filter = ("status", "plan")
    search_fields = ("user__email",)


@admin.register(TokenLedger)
class TokenLedgerAdmin(admin.ModelAdmin):
    list_display = ("user", "delta", "reason", "balance_after", "created_at")
    list_filter = ("reason",)
    search_fields = ("user__email",)
    # Append-only: no editing from the admin.
    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("user", "gateway", "amount", "currency", "status", "created_at")
    list_filter = ("gateway", "status")
    search_fields = ("user__email", "idem_key", "gateway_payment_id")
    readonly_fields = ("raw_webhook", "idem_key")
