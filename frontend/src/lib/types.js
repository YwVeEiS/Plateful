// Shapes of the printer data the backend sends (/api/printers, live channel "printer"), as JSDoc types for
// svelte-check. They mirror backend/app/printers/types.py (PrinterState, Tool, Capabilities); change both together.
// Use them with `// @ts-check` and `@param {import('./types.js').Printer} printer` (see lib/printer.js).

/**
 * @typedef {'offline' | 'idle' | 'preparing' | 'printing' | 'paused' | 'finished' | 'error'} Status
 */

/**
 * @typedef {object} Temp
 * @property {number} cur
 * @property {number | null} target  null: a sensor without a heater
 */

/**
 * @typedef {object} Temps
 * @property {Temp[]} [nozzle]  one per extruder
 * @property {Temp | null} [bed]
 * @property {Temp | null} [chamber]
 */

/**
 * A tool (extruder), AMS/ACE slot or filament lane.
 * @typedef {object} Tool
 * @property {number} index  what a mapping refers to (Bambu's external spool: 254)
 * @property {string} label  as the printer's screen names it ("1", "A1", "1A", "ext")
 * @property {string | null} [type]  material, e.g. "PLA"
 * @property {string | null} [sub_type]
 * @property {string | null} [vendor]
 * @property {string | null} [color]  "#RRGGBB"
 * @property {boolean} [empty]
 * @property {boolean} [detected]
 * @property {boolean | null} [loaded]  null: the printer doesn't say
 * @property {number | null} [remain]  percent left
 * @property {string | null} [bambu_id]
 * @property {string | null} [uuid]
 * @property {string | null} [card_uid]
 * @property {number | null} [spool_id]
 * @property {number | null} [weight]
 * @property {string} [unit]
 * @property {number | null} [humidity]
 * @property {number | null} [humidity_level]
 * @property {boolean} [manual]  filament set by hand
 * @property {{name?: string, id?: number} | null} [profile]
 */

/**
 * AMS backup / U1 refill: labels of the slots.
 * @typedef {object} Refill
 * @property {string | null} from
 * @property {string | null} to
 */

/**
 * The live state of a printer (backend: PrinterState).
 * @typedef {object} PrinterState
 * @property {Status} status
 * @property {string | null} stage
 * @property {number | null} progress  0..1
 * @property {number | null} remaining  seconds
 * @property {number | null} elapsed  seconds
 * @property {number | null} layer
 * @property {number | null} layers
 * @property {string | null} job_file
 * @property {string | null} job_name
 * @property {Temps} temps
 * @property {Tool[]} tools
 * @property {string | null} error
 * @property {string | null} message
 * @property {number | null} updated
 * @property {boolean | null} light
 * @property {number | null} speed  level 1..4
 * @property {Record<string, number>} fans  0..1
 * @property {number | null} active_tool
 * @property {string[]} skipped_objects
 * @property {string | null} current_object
 * @property {{diameter: string, type: string | null} | null} nozzle
 * @property {string | null} changer
 * @property {number | null} [speed_percent]
 * @property {string} [homed]
 * @property {Refill} [refill]
 * @property {Refill[]} [refills]
 */

/**
 * What a printer can do: the connection's (backend CAPABILITIES) and the model's (catalog.capabilities).
 * @typedef {object} Capabilities
 * @property {boolean} can_remap
 * @property {boolean} bed_level_option
 * @property {boolean} timelapse_option
 * @property {boolean} timelapse_default
 * @property {boolean} manual_lanes
 * @property {'ams' | 'toolchanger' | 'qidi_box' | null} filament_system
 * @property {boolean} spool_link
 * @property {boolean} plateful_books_usage
 * @property {string | null} rfid_vendor
 * @property {'ids' | 'defined' | null} skip_objects
 * @property {boolean} temp_control
 * @property {'always' | 'printing' | null} fan_control
 * @property {number} speed_levels
 * @property {boolean} jog
 * @property {'log' | 'send' | null} gcode_console
 * @property {boolean} macros
 * @property {boolean} filament_load
 * @property {'slot' | 'current' | null} filament_unload
 * @property {boolean} timelapses
 * @property {string | null} experimental
 * @property {'live' | 'pause' | null} filament_swap
 * @property {number[] | null} bed_size
 * @property {string | null} gcode_flavor
 * @property {boolean} auto_flow_dynamics
 * @property {boolean} tool_offset
 * @property {boolean} bed_mesh
 */

/**
 * A printer as /api/printers delivers it (manager.public).
 * @typedef {object} Printer
 * @property {number} id
 * @property {string} name
 * @property {string} model
 * @property {string} protocol
 * @property {string} host
 * @property {string | null} [serial]
 * @property {boolean} [has_access_code]
 * @property {Record<string, any>} [settings]
 * @property {boolean} [plate_clear]
 * @property {number} [power_w_default]
 * @property {Partial<Capabilities>} [capabilities]
 * @property {{id: string, name: string}[]} [cameras]
 * @property {PrinterState | Record<string, never>} [state]  {} while not connected
 */

/** Translation function of lib/i18n.svelte.js. @typedef {(key: string, params?: Record<string, any>) => string} Translate */

export {};
