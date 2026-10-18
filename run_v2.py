"""Convenience entry point; run from this project folder."""
import sys
from abc_furniture.__main__ import main
if __name__=='__main__':
    sys.argv=[sys.argv[0],'run','--scenario','data/multi_order.json','--db','output/multi.sqlite3','--reports','output/multi_reports',*sys.argv[1:]]
    main()
