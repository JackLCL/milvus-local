/* Only the self-contained C installer. No engine code is linked here. */
SECTIONS { /DISCARD/ : { *(.eh_frame .eh_frame.* .comment) } } INSERT BEFORE .text;
