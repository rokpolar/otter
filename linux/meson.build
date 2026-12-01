project('otter', version: '1.0.0')

python = import('python').find_installation('python3')
python.install_sources(
  ['otter/__init__.py', 'otter/__main__.py', 'otter/app.py'],
  pure: true, subdir: 'otter',
)
python.install_sources(
  ['otter/features/__init__.py', 'otter/features/sidecar.py'],
  pure: true, subdir: 'otter/features',
)

conf = configuration_data()
conf.set('PYTHON', python.full_path())
configure_file(
  input: 'otter/otter.in',
  output: 'otter',
  configuration: conf,
  install: true,
  install_dir: get_option('bindir'),
  install_mode: 'rwxr-xr-x',
)

install_data('data/otter.desktop', install_dir: get_option('datadir') / 'applications')


# Shared Windows/Ubuntu USB host; macOS continues to use its native package.
python.install_sources(
  [
    '../sidecar_host/otter_sidecar/__init__.py',
    '../sidecar_host/otter_sidecar/model.py',
    '../sidecar_host/otter_sidecar/protocol.py',
    '../sidecar_host/otter_sidecar/h264.py',
    '../sidecar_host/otter_sidecar/i18n.py',
    '../sidecar_host/otter_sidecar/scroll.py',
    '../sidecar_host/otter_sidecar/diagnostics.py',
    '../sidecar_host/otter_sidecar/adb.py',
    '../sidecar_host/otter_sidecar/session.py',
    '../sidecar_host/otter_sidecar/streaming.py',
    '../sidecar_host/otter_sidecar/linux.py',
    '../sidecar_host/otter_sidecar/dbus.py',
    '../sidecar_host/otter_sidecar/capture.py',
    '../sidecar_host/otter_sidecar/gnome.py',
    '../sidecar_host/otter_sidecar/x11.py',
    '../sidecar_host/otter_sidecar/windows.py',
    '../sidecar_host/otter_sidecar/win32.py',
    '../sidecar_host/otter_sidecar/ffmpeg.py',
    '../sidecar_host/otter_sidecar/cli.py',
  ],
  pure: true,
  subdir: 'otter_sidecar',
)
install_data('../docs/SIDECAR-HOSTS.md', install_dir: get_option('datadir') / 'doc' / 'otter')
