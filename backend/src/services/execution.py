import logging

from src.database import engine
from src.domain.closures import load_closures
from src.domain.engine import compute
from src.domain.inputs import Payload
from src.encoding import canonical
from src.repositories.runs import claim_next, finish
from src.repositories.versions import read_version


logger = logging.getLogger(__name__)


def execute_next() -> bool:
    claimed = claim_next()
    if claimed is None:
        return False
    run_id, claim, actor, payload, closure_version_id = claimed
    parsed = Payload.model_validate(payload)
    try:
        version = read_version(closure_version_id)
        if version is None:
            raise LookupError(f"封航版本不存在: {closure_version_id}")
        evidence = compute(parsed, load_closures(version["closures"]), engine)
        canonical(evidence)
    except Exception:
        logger.exception("Domain calculation failed for run %s", run_id)
        finish(run_id, claim, actor, parsed, error="Business calculation failed. See worker logs.")
    else:
        if not finish(run_id, claim, actor, parsed, evidence=evidence):
            logger.warning("Ignoring result for expired claim on %s", run_id)
    return True
