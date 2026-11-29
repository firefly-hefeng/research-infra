import shutil
import subprocess
import sys
from pathlib import Path


PROJECT = Path(__file__).resolve().parents[1]


def test_standalone_kernel_import_and_fixed_retrieval_protocol(tmp_path):
    deployment = tmp_path / "isolated" / "research-progress-next"
    kernel = deployment / "research_weekly" / "experiment_kernel"
    kernel.mkdir(parents=True)
    shutil.copy2(PROJECT / "research_weekly" / "__init__.py", deployment / "research_weekly" / "__init__.py")
    for source in (PROJECT / "research_weekly" / "experiment_kernel").glob("*.py"):
        shutil.copy2(source, kernel / source.name)

    # The isolated interpreter gets only the copied source, never the adjacent portal tools.
    portal_tools = deployment.parent / "research-data-center-next" / "tools"
    assert not portal_tools.exists()
    script = r'''
import sys
from pathlib import Path

deployment = Path(sys.argv[1]).resolve()
assert not (deployment.parent / "research-data-center-next" / "tools").exists()
sys.path.insert(0, str(deployment))
assert all("research-data-center-next" not in entry for entry in sys.path)

from research_weekly.experiment_kernel import research_experiment as kernel

expected = deployment / "research_weekly" / "experiment_kernel"
assert all(Path(module.__file__).resolve().parent == expected
           for module in (kernel, kernel.audio, kernel.dc))
sources = {
    "directions": {"items": []},
    "research": {},
    "library": {"items": []},
    "papers": {"papers": [
        {"id": "title-hit", "bibliography": {"title": "Spatial audio datasets", "doi": "10.0/example"}},
        {"id": "metadata-hit", "bibliography": {"title": "Unrelated title", "tags": ["spatial audio"]}},
        {"id": "not-a-hit", "bibliography": {"title": "Another topic"}},
    ]},
    "progress": {},
}
plan = kernel.build_plan("Spatial audio", sources)
assert [protocol["id"] for protocol in plan["protocols"]] == [kernel.SEARCH]
result = kernel.execute_plan(plan, sources)
assert result["status"] == "completed"
retrieval = result["results"][0]
assert retrieval["metrics"]["title_matches"] == 1
assert retrieval["metrics"]["incremental_matches"] == 1
assert retrieval["metrics"]["expanded_matches"] == 2
assert retrieval["metrics"]["expanded_doi_pct"] == 50
assert [(row["id"], row["match"]) for row in retrieval["matched_records"]] == [
    ("title-hit", "title"), ("metadata-hit", "metadata_only")
]
'''
    subprocess.run(
        [sys.executable, "-I", "-c", script, str(deployment)],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
