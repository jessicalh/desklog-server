#!/bin/bash

# Desklog Test Framework Launcher
# Starts the Flask-based web dashboard for managing the Desklog Server

echo "🚀 Starting Desklog Test Framework..."
echo

# Check if we're in the right directory
if [ ! -f "app.py" ]; then
    echo "❌ Error: app.py not found. Please run this script from the test-framework directory."
    exit 1
fi

# Check if Python 3 is available
if ! command -v python3 &> /dev/null; then
    echo "❌ Error: python3 not found. Please install Python 3."
    exit 1
fi

# Check if required packages are installed
python3 -c "import flask, psutil" &> /dev/null
if [ $? -ne 0 ]; then
    echo "⚠️  Warning: Required Python packages may not be installed."
    echo "   Run: pip install -r requirements.txt"
    echo
fi

# Optional: Run setup check
if [ -f "test_setup.py" ] && [ "$1" != "--skip-check" ]; then
    echo "🔍 Running setup check..."
    python3 test_setup.py
    if [ $? -ne 0 ]; then
        echo
        echo "❌ Setup check failed. Please fix the issues above."
        echo "   Or run: ./go.sh --skip-check to bypass the check"
        exit 1
    fi
    echo
fi

# Start the Flask server
echo "🧪 Launching Desklog Test Framework Dashboard..."
echo "   URL: http://127.0.0.1:5000"
echo "   Press Ctrl+C to stop"
echo

exec python3 app.py