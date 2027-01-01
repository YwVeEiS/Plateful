// U1: a tool without loaded filament is loaded before the start (backend printing/jobs.py, lib/precheck.js).
export default {
  printers: {
    queue_loading: 'Loading filament into tool {label} …',
    queue_loading_n: 'Loading filament into tool {label} ({n} of {of}) …',
  },
  print: {
    started_loading: 'Loading filament into tool {tools} first, then the print starts on {name}',
  },
  errors: {
    interrupted: 'The server restarted while sending. Check whether the printer is printing, otherwise start again.',
    load_failed: "The filament in tool {tool} didn't load. Nothing was started.",
    load_timeout: 'Loading tool {tool} took too long. Nothing was started. Check the printer.',
    tool_no_filament: 'There is no spool in tool {tools}. Insert it, then the print can start.',
    tool_autoload_off: 'Automatic loading is off for tool {tools} on the printer. Load it at the printer.',
  },
  precheck: {
    autoload: "Tool {slot} isn't loaded.",
    autoload_why: 'Plateful loads the filament before the start. That takes a minute or two, then the print starts.',
    no_spool: 'There is no spool in tool {slot}.',
    no_spool_why: "Insert the spool and push the filament into the feeder, or the print won't start.",
  },
};
