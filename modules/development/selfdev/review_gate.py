"""Require a fresh structured review of the entire diff before proposing changes."""

def review_ok(result) -> bool:
    return (isinstance(result, dict) and result.get('complete') is True
            and isinstance(result.get('findings'), list)
            and all(isinstance(f, dict) and f.get('severity') == 'minor' for f in result['findings']))
