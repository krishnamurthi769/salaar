from django.urls import path

from apps.organisations.views import (
    CurrentOrganizationView,
    OrganizationDetailView,
    OrganizationListCreateView,
)

urlpatterns = [
    path("organizations", OrganizationListCreateView.as_view(), name="organization-list"),
    path("organizations/current", CurrentOrganizationView.as_view(), name="organization-current"),
    path("organizations/<uuid:pk>", OrganizationDetailView.as_view(), name="organization-detail"),
]
