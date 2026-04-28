import subprocess
import sys
from importlib.metadata import distributions

def check_and_install_dependencies():
    """
    Reads requirements.txt and installs any missing packages.
    """
    try:
        with open('requirements.txt', 'r') as f:
            requirements = [line.strip() for line in f if line.strip()]
    except FileNotFoundError:
        print("Error: requirements.txt not found. Please create it.")
        sys.exit(1)

    # Use the modern importlib.metadata to get installed packages
    installed_packages = {dist.metadata['name'].lower() for dist in distributions()}
    
    # Normalize requirement names (e.g., "PyQt5" vs "pyqt5")
    normalized_requirements = {req.split('==')[0].strip().lower() for req in requirements}
    
    try:
        installed_packages = {dist.metadata['name'].lower() for dist in distributions()}
    except Exception:
        installed_packages = set() # Fallback for older environments

    missing_packages = [req for req in requirements if req.split('==')[0].strip().lower() not in installed_packages]

    if missing_packages:
        print(f"Installing missing packages: {', '.join(missing_packages)}")
        try:
            subprocess.check_call([sys.executable, '-m', 'pip', 'install', *missing_packages])
            print("All dependencies are now installed.")
        except subprocess.CalledProcessError:
            print("Error: Failed to install one or more packages. Please install them manually.")
            sys.exit(1)

if __name__ == "__main__":
    check_and_install_dependencies()
    print("\n--- Starting simulator ---")
    import main