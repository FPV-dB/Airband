"""Profile registry joining the OOK frontend to receive-only observations."""

from __future__ import annotations

from collections.abc import Iterable

from ..rfscan.models import RFEvent
from .frontend import OOKPulseExtractor
from .models import AccessSignalObservation
from .profiles import AccessSignalProfile, MarantecStatic49Profile, SecurityPlusV1Profile


class AccessSignalDetector:
    def __init__(
        self,
        profiles: Iterable[AccessSignalProfile] | None = None,
        *,
        extractor: OOKPulseExtractor | None = None,
    ) -> None:
        self.profiles = tuple(
            profiles or (SecurityPlusV1Profile(), MarantecStatic49Profile())
        )
        self.extractor = extractor or OOKPulseExtractor()

    @classmethod
    def for_profile(cls, profile: str) -> "AccessSignalDetector":
        profiles: tuple[AccessSignalProfile, ...]
        if profile == "secplus_v1":
            profiles = (SecurityPlusV1Profile(),)
        elif profile == "marantec_static49":
            profiles = (MarantecStatic49Profile(),)
        elif profile == "auto":
            profiles = (SecurityPlusV1Profile(), MarantecStatic49Profile())
        else:
            raise ValueError(f"unknown access-signal profile: {profile}")
        return cls(profiles)

    def analyse(self, event: RFEvent) -> AccessSignalObservation | None:
        pulses = self.extractor.extract(event)
        observations = [
            observation
            for profile in self.profiles
            if (
                observation := profile.analyse(
                    pulses,
                    event.centre_frequency_hz,
                )
            )
            is not None
        ]
        return (
            max(observations, key=lambda observation: observation.confidence)
            if observations
            else None
        )
