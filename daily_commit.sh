#!/bin/bash
# Daily commit script for track record
# Usage: ./daily_commit.sh

git add reports/ README.md data/trades.db
git commit -m "track record: $(date +%Y-%m-%d)
git push origin main

echo "Published daily track record to GitHub"
