from django.urls import path

from apps.billing.views import (
    CheckoutView,
    PlanListView,
    RazorpayWebhookView,
    UsageView,
)

urlpatterns = [
    path("billing/plans", PlanListView.as_view(), name="billing-plans"),
    path("billing/checkout", CheckoutView.as_view(), name="billing-checkout"),
    path("usage", UsageView.as_view(), name="usage"),
    path("webhooks/razorpay", RazorpayWebhookView.as_view(), name="razorpay-webhook"),
]
