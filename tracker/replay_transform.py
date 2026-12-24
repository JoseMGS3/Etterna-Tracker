"""Explicit 4K geometry policy, shared by judging and plotting."""
from dataclasses import replace
import re

# Mirror is the only permitted geometry transformation. Cosmetic options
# are not in this list; native score validity is still checked separately.
BLOCKED_TRANSFORMS = frozenset("""
shuffle supershuffle softshuffle backwards leftright rightleft left right
little wide big quick bmrize skippy echo stomp planted floored twister
nohands noquads nojumps nostretch norolls noholds nomines mines attackmines
holdrolls holdstorolls nolifts nofakes invert
""".split())

def tokens(value):
    if not isinstance(value, str):
        return set()
    return {re.sub(r"^100%\s+", "", t.strip().casefold()) for t in value.split(",")}

def blocked_transforms(*values):
    return sorted(set().union(*(tokens(v) for v in values)) & BLOCKED_TRANSFORMS)

def mirror_enabled(profile, header):
    if blocked_transforms(profile, header):
        raise ValueError("Incompatible chart transformation")
    a, b = ("mirror" in tokens(v) for v in (profile, header))
    if a != b:
        raise ValueError("Mirror modifier differs between profile and replay")
    return a

def mirrored_geometry(geometry):
    """Reflect all lane-bearing geometry, retaining original times and row clock."""
    def lane(c):
        if type(c) is not int or not 0 <= c < 4:
            raise ValueError("Mirror requires four valid columns")
        return 3-c
    def key(k):
        return lane(k[0]), k[1]
    def mapping(d):
        return {key(k):v for k,v in d.items()}
    return replace(geometry, anchors=mapping(geometry.anchors),
                   notes=sorted(((lane(c),h,t) for c,h,t in geometry.notes),
                                key=lambda n:(n[1],n[0])),
                   mines={key(k) for k in geometry.mines},
                   lifts={key(k) for k in geometry.lifts},
                   rolls=mapping(geometry.rolls),holds=mapping(geometry.holds))
