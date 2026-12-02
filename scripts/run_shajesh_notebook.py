"""Execute the fixed Shajesh V1 walkthrough and retain real notebook outputs."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid
from datetime import datetime, timezone

import nbformat
from nbclient import NotebookClient


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--reference-dir', type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    notebook_path = root / 'notebooks/19_shajesh_v1.ipynb'
    notebook = nbformat.read(notebook_path, as_version=4)
    nbformat.validate(notebook)
    environment = dict(os.environ)
    environment['SPBUY_DATA_DIR'] = str(args.data_dir.resolve())
    environment['SPBUY_REFERENCE_DIR'] = str(args.reference_dir.resolve())
    execution_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8]
    environment['SPBUY_NOTEBOOK_EXECUTION_ID'] = execution_id
    environment['PATH'] = str(Path(sys.executable).parent) + os.pathsep + environment.get('PATH', '')
    runtime = root / 'artifacts/shajesh/notebook_runtime'
    runtime.mkdir(parents=True, exist_ok=True)
    environment['JUPYTER_RUNTIME_DIR'] = str(runtime)
    environment['IPYTHONDIR'] = str(runtime / 'ipython')
    client = NotebookClient(
        notebook, timeout=600, startup_timeout=30, kernel_name='python3', allow_errors=False,
        resources={'metadata': {'path': str(root)}},
        on_cell_start=lambda cell, cell_index: print(
            f'Executing cell {cell_index + 1}/{len(notebook.cells)}', flush=True,
        ) if cell.cell_type == 'code' else None,
    )
    client.execute(env=environment)
    code_cells = [cell for cell in notebook.cells if cell.cell_type == 'code']
    if any(cell.execution_count is None for cell in code_cells):
        raise RuntimeError('A code cell was not executed')
    if any(output.output_type == 'error' for cell in code_cells for output in cell.outputs):
        raise RuntimeError('The executed notebook contains an error')
    notebook.metadata['spbuy_execution'] = {
        'source_commit': subprocess.check_output(
            ['git', 'rev-parse', 'HEAD'], cwd=root, text=True,
        ).strip(),
        'purpose': 'fixed V1 reproduction, not a new candidate search',
        'code_cells_executed': len(code_cells),
    }
    nbformat.validate(notebook)
    nbformat.write(notebook, notebook_path)
    # Publish only the portable aggregate receipt; raw data and model files stay ignored.
    receipt_path = root / 'artifacts/shajesh/tree_v1/notebook' / execution_id / 'notebook_summary.json'
    receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
    receipt['notebook'] = 'notebooks/19_shajesh_v1.ipynb'
    receipt['code_cells_executed'] = len(code_cells)
    receipt['source_commit'] = notebook.metadata['spbuy_execution']['source_commit']
    (root / 'docs/evidence/shajesh_v1_notebook.json').write_text(
        json.dumps(receipt, indent=2, allow_nan=False) + '\n', encoding='utf-8',
    )
    print(json.dumps({'notebook': receipt['notebook'],
                      'code_cells_executed': len(code_cells),
                      'metrics_match': receipt['metrics_and_threshold_match_published'],
                      'reload_match': receipt['reloaded_predictions_match']}, indent=2))


if __name__ == '__main__':
    main()
