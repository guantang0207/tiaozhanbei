from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_frontend_business_pages_live_in_features_only() -> None:
    features = {
        "auth", "courses", "planning", "knowledge", "practice",
        "review", "variants", "profile", "onboarding",
    }
    assert features <= {path.name for path in (ROOT / "src" / "features").iterdir() if path.is_dir()}
    assert not (ROOT / "src" / "pages").exists()
    assert not (ROOT / "src" / "api").exists()
    assert not (ROOT / "src" / "App.jsx").exists()
