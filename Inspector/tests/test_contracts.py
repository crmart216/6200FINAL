from datetime import datetime, timezone

from Inspector.contracts import CaptureMetadata, InspectionRow


def test_capture_boundary():
    capture = CaptureMetadata(run_id="rehearsal", group_id="room", capturing_member="Bob",
                              epoch=2, captured_at=datetime.now(timezone.utc), cutoff=7)
    assert capture.relation(7) == "Before T"
    assert capture.relation(8) == "After T"
    row = InspectionRow(transcript_index=7, epoch=1, relation=capture.relation(7),
                        result="Authentication failed")
    assert row.plaintext is None
