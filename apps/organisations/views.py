from __future__ import annotations

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.organisations.models import Organization
from apps.organisations.scoped import org_for
from apps.organisations.serializers import (
    OrganizationCreateSerializer,
    OrganizationSerializer,
)


class OrganizationListCreateView(APIView):
    """GET /v1/organizations — list the caller's organisations.
    POST /v1/organizations — create a new organisation (caller is owner).
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        orgs = Organization.for_user(request.user)
        serializer = OrganizationSerializer(orgs, many=True, context={"request": request})
        current = org_for(request)
        return Response({
            "organizations": serializer.data,
            "current": OrganizationSerializer(current, context={"request": request}).data if current else None,
        })

    def post(self, request):
        serializer = OrganizationCreateSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        org = serializer.save()
        return Response(
            OrganizationSerializer(org, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )


class CurrentOrganizationView(APIView):
    """GET /v1/organizations/current — active organisation for the current request context."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        current = org_for(request)
        if not current:
            return Response(
                {"code": "no_organization", "message": "No active organization found for this user."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(OrganizationSerializer(current, context={"request": request}).data)


class OrganizationDetailView(APIView):
    """GET / PATCH /v1/organizations/{id} — view or update an organisation."""

    permission_classes = [IsAuthenticated]

    def _get_org(self, request, pk):
        return Organization.for_user(request.user).filter(id=pk).first()

    def get(self, request, pk):
        org = self._get_org(request, pk)
        if not org:
            return Response({"code": "not_found", "message": "Organization not found."}, status=404)
        return Response(OrganizationSerializer(org, context={"request": request}).data)

    def patch(self, request, pk):
        org = self._get_org(request, pk)
        if not org:
            return Response({"code": "not_found", "message": "Organization not found."}, status=404)
        if not org.can_administer(request.user):
            return Response(
                {"code": "permission_denied", "message": "Only admins can update organization settings."},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = OrganizationSerializer(org, data=request.data, partial=True, context={"request": request})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)
