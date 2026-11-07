"""Serialisers for the agent entity."""
from __future__ import annotations

from rest_framework import serializers

from apps.agents.identity import MOTIFS
from apps.agents.models_agent import Agent


class AgentSerializer(serializers.ModelSerializer):
    look = serializers.DictField(required=False)

    class Meta:
        model = Agent
        fields = ("id", "name", "role", "purpose", "instructions", "motif", "look",
                  "worker", "tools", "status", "activity", "is_default", "position")
        read_only_fields = ("id", "status", "activity", "is_default")

    def validate_motif(self, value):
        if value not in MOTIFS:
            raise serializers.ValidationError(
                f"Unknown motif. Choose one of: {', '.join(MOTIFS)}."
            )
        return value

    def validate_name(self, value):
        value = (value or "").strip()
        if not value:
            raise serializers.ValidationError("An agent needs a name.")
        return value
