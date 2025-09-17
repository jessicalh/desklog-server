#!/usr/bin/env python3

import os
import subprocess
import sys

def check_setup():
    """Check if the test framework setup is correct"""
    print("🔍 Checking test framework setup...")
    
    issues = []
    
    # Check if we're in the right directory
    current_dir = os.path.dirname(os.path.abspath(__file__))
    parent_dir = os.path.dirname(current_dir)
    
    # Check for Cargo.toml
    cargo_path = os.path.join(parent_dir, "Cargo.toml")
    if not os.path.exists(cargo_path):
        issues.append(f"❌ Cargo.toml not found at {cargo_path}")
    else:
        print(f"✅ Found Cargo.toml at {cargo_path}")
    
    # Check for config.toml
    config_path = os.path.join(parent_dir, "config.toml")
    if not os.path.exists(config_path):
        issues.append(f"❌ config.toml not found at {config_path}")
    else:
        print(f"✅ Found config.toml at {config_path}")
    
    # Check if cargo is available
    try:
        result = subprocess.run(["cargo", "--version"], 
                              capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            print(f"✅ Cargo available: {result.stdout.strip()}")
        else:
            issues.append("❌ Cargo command failed")
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
        issues.append("❌ Cargo not found - please install Rust and Cargo")
    
    # Check required Python packages
    required_packages = ['flask', 'psutil']
    for package in required_packages:
        try:
            __import__(package)
            print(f"✅ Python package '{package}' available")
        except ImportError:
            issues.append(f"❌ Python package '{package}' not found - run: pip install {package}")
    
    # Check if ports are available
    import socket
    ports_to_check = [5000, 3000, 3001]
    for port in ports_to_check:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            result = s.connect_ex(('127.0.0.1', port))
            if result == 0:
                issues.append(f"⚠️  Port {port} is already in use")
            else:
                print(f"✅ Port {port} is available")
    
    print("\n" + "="*50)
    if issues:
        print("🚨 Setup Issues Found:")
        for issue in issues:
            print(f"  {issue}")
        print("\nPlease fix these issues before running the test framework.")
        return False
    else:
        print("🎉 Setup looks good! You can start the test framework.")
        print("\nTo start:")
        print("  python3 app.py")
        return True

if __name__ == '__main__':
    success = check_setup()
    sys.exit(0 if success else 1)