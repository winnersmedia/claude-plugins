#!/bin/bash
# Logo Extractor — start script
# Usage: ./start.sh
#
# Set LOGO_OUTPUT_DIR to change where logos are saved (default: ./logos)
# Set PORT to change the port (default: 5000)

cd "$(dirname "$0")"
pip install -r requirements.txt -q
echo ""
echo "  Starting Logo Extractor..."
echo "  Open http://localhost:${PORT:-5000} in your browser"
echo ""
python app.py
