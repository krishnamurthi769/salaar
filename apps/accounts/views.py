"""Auth endpoints: signup, login, refresh, logout, me."""
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView

from apps.accounts.models import User, UserSession
from apps.accounts.serializers import SignupSerializer, UserSerializer
from apps.accounts.tokens import SalaarTokenObtainPairSerializer


def _issue_tokens(user, request) -> dict:
    """Mint an access/refresh pair and record the device session."""
    refresh = RefreshToken.for_user(user)
    UserSession.objects.create(
        user=user,
        refresh_jti=str(refresh["jti"]),
        user_agent=request.headers.get("User-Agent", "")[:300],
        ip_address=request.META.get("REMOTE_ADDR"),
    )
    return {"access": str(refresh.access_token), "refresh": str(refresh)}


class SignupView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_scope = "anon"

    def post(self, request):
        serializer = SignupSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        # An account must never be organisation-less. Provision their personal org immediately.
        from apps.organisations.models import ensure_personal_organization
        ensure_personal_organization(user)

        # The welcome allowance is granted exactly once, here.
        from apps.billing.services import TokenService

        TokenService.ensure_signup_grant(user)
        tokens = _issue_tokens(user, request)
        return Response(
            {"user": UserSerializer(user).data, **tokens}, status=status.HTTP_201_CREATED
        )


class LoginView(TokenObtainPairView):
    """Login. Returns tokens plus the user object, and records the device session."""

    serializer_class = SalaarTokenObtainPairSerializer


class RefreshView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]

    def post(self, request):
        raw = request.data.get("refresh")
        if not raw:
            return Response(
                {"code": "missing_refresh", "message": "A refresh token is required.",
                 "retryable": False, "trace_id": getattr(request, "correlation_id", None)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            old = RefreshToken(raw)
            old.blacklist()
            UserSession.objects.filter(refresh_jti=str(old["jti"])).update(revoked_at=timezone.now())
            user = User.objects.get(id=old["sub"])
            tokens = _issue_tokens(user, request)
        except (TokenError, User.DoesNotExist):
            return Response(
                {"code": "invalid_refresh", "message": "This refresh token is no longer valid.",
                 "retryable": False, "trace_id": getattr(request, "correlation_id", None)},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        return Response(tokens)


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        raw = request.data.get("refresh")
        if raw:
            try:
                token = RefreshToken(raw)
                token.blacklist()
                UserSession.objects.filter(
                    user=request.user, refresh_jti=str(token["jti"])
                ).update(revoked_at=timezone.now())
            except TokenError:
                pass
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user).data)
