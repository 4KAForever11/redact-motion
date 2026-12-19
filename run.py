import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))
if "--worker" in sys.argv:
    from redactor.worker import run

    run()
else:
    from redactor.ui import main

    main()
