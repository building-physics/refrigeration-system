# Refrigeration Module
This folder contains the core Python modules for building and exporting OpenStudio-compatible refrigeration system objects. Each file handles a specific part of the modeling pipeline, from data access to JSON export.

**This is a work in progress.**

## Folder Structure

```
refrigeration/
├── __init__.py               # Initializes the package
├── building_unit.py          # Defines building units and naming logic
├── mode_selection.py         # Automated and user-defined system setup
├── json_io.py                # Export functions for refrigeration JSON files
├── db_utils.py               # Load case and walk-in data from DB
├── compressor.py             # Compressor generation and curve logic
├── condenser.py              # Condenser and heat-rejection curve generation
├── definitions.py            # Export referenced schedules and case curves
├── rack_assignment.py        # Assigns cases/walk-ins to MT/LT racks
├── case_walkin_objects.py    # Create refrigeration case and walk-in objects
├── system_objects.py         # Build system structure and object lists
├── full_export.py            # Export complete system JSON
└── utils.py                  # Utility functions for formatting and naming
```

## Module Overview

- **`__init__.py`**  
  Initializes the module namespace for import use.

- **`building_unit.py`**  
  Defines building unit metadata and naming logic for refrigeration objects.

- **`case_walkin_objects.py`**  
  Handles creation of case and walk-in objects using template-specific data.

- **`compressor.py`**  
  Generates compressor objects and performance curves based on template and suction type (MT/LT).

- **`condenser.py`**  
  Sizes condensers and builds their heat-rejection curves. The curve uses temperature
  difference in degrees Celsius as input and heat rejection in watts as output. The
  system minimum condensing temperature is 25 °C for both MT and LT.

- **`definitions.py`**
  Includes the referenced schedule and case-curve definitions from the selected 2.2.0
  database in the case/walk-in and full-system exports. Timed defrosts start on a
  shared hourly sequence, and drip-down includes the defrost period and additional
  drainage time. Off-cycle loads reference an always-off defrost schedule.
  Rulesets reference a default day through `DefaultDayScheduleName`. Day schedule
  `TimeValues` record the time at which each value ends.

- **`db_utils.py`**  
  Provides utilities for loading refrigeration data from the database (cases, walk-ins, etc).

- **`full_export.py`**  
  Coordinates the full export process of refrigeration systems into OpenStudio JSON format.

- **`json_io.py`**  
  Reads and writes JSON files for compressor, condenser, system, case, walkin objects.

- **`mode_selection.py`**  
  Implements logic for selecting automated or user-defined modes and associated configurations.

- **`rack_assignment.py`**  
  Assigns refrigeration racks based on thermal loads and operation type groupings.

- **`system_objects.py`**  
  Builds high-level system objects (e.g., operation type, refrigeration systems) and links components together.

- **`utils.py`**  
  Helper functions used across modules for formatting and naming.

---