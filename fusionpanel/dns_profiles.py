"""Ordered public resolver profiles shared by the installer and the panel."""

from typing import NamedTuple


class Profile(NamedTuple):
    provider: str
    name: str
    purpose: str
    ipv4: tuple[str, str]
    ipv6: tuple[str, ...] = ()


PROFILES = (
    Profile(
        "Cloudflare",
        "Standard",
        "No content filtering",
        ("1.1.1.1", "1.0.0.1"),
        ("2606:4700:4700::1111", "2606:4700:4700::1001"),
    ),
    Profile(
        "Cloudflare",
        "Security",
        "Blocks malware and phishing",
        ("1.1.1.2", "1.0.0.2"),
        ("2606:4700:4700::1112", "2606:4700:4700::1002"),
    ),
    Profile(
        "Cloudflare",
        "Family",
        "Blocks malware, phishing and adult content",
        ("1.1.1.3", "1.0.0.3"),
        ("2606:4700:4700::1113", "2606:4700:4700::1003"),
    ),
    Profile(
        "Google",
        "Public DNS",
        "General-purpose DNS",
        ("8.8.8.8", "8.8.4.4"),
        ("2001:4860:4860::8888", "2001:4860:4860::8844"),
    ),
    Profile(
        "Quad9",
        "Secure",
        "Blocks malicious domains",
        ("9.9.9.9", "149.112.112.112"),
        ("2620:fe::fe", "2620:fe::9"),
    ),
    Profile(
        "Quad9",
        "Unfiltered",
        "No threat blocking",
        ("9.9.9.10", "149.112.112.10"),
        ("2620:fe::10", "2620:fe::fe:10"),
    ),
    Profile(
        "Quad9",
        "Secure + ECS",
        "Threat blocking with location hints",
        ("9.9.9.11", "149.112.112.11"),
        ("2620:fe::11", "2620:fe::fe:11"),
    ),
    Profile(
        "Quad9",
        "Unfiltered + ECS",
        "Location hints without threat blocking",
        ("9.9.9.12", "149.112.112.12"),
        ("2620:fe::12", "2620:fe::fe:12"),
    ),
    Profile(
        "AdGuard",
        "Default",
        "Blocks ads and trackers",
        ("94.140.14.14", "94.140.15.15"),
        ("2a10:50c0::ad1:ff", "2a10:50c0::ad2:ff"),
    ),
    Profile(
        "AdGuard",
        "Family",
        "Blocks ads, trackers and adult content, enables Safe Search where possible",
        ("94.140.14.15", "94.140.15.16"),
        ("2a10:50c0::bad1:ff", "2a10:50c0::bad2:ff"),
    ),
    Profile(
        "AdGuard",
        "Unfiltered",
        "No content filtering",
        ("94.140.14.140", "94.140.14.141"),
        ("2a10:50c0::1:ff", "2a10:50c0::2:ff"),
    ),
    Profile(
        "OpenDNS",
        "Standard",
        "General-purpose DNS",
        ("208.67.222.222", "208.67.220.220"),
        ("2620:119:35::35", "2620:119:53::53"),
    ),
    Profile("OpenDNS", "FamilyShield", "Blocks adult content", ("208.67.222.123", "208.67.220.123")),
)
