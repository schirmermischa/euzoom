<?php
/**
 * Which ADQL queries the EuZoom proxy forwards to SIMBAD / NED / the ESA archive.
 *
 * The viewer only sends cone searches on a few known tables, a few metadata look-ups and a join of two Euclid tables inside the
 * same cone; everything else is refused, so the proxy cannot be used as a general query service. Same rules as
 * src/euzoom/tapguard.py (the Python relay); the shared test cases are tests/tap_vectors.json.
 */
if ( ! defined( 'ABSPATH' ) ) { exit; }

define( 'EUZOOM_MAX_LEN', 2000 );
define( 'EUZOOM_MAX_REC', 20000 );
define( 'EUZOOM_MAX_TOP', 1000001 );

/** @return string|null  null if the query may be forwarded, else a short reason (for logs; do not show it to the client) */
function euzoom_check_adql( $service, $q ) {
	$tables = array(
		'simbad' => array( array( 'basic', 'data' ), array( 'ident', 'ident' ), array( 'otypedef', 'meta' ) ),
		'ned'    => array( array( 'objdir', 'data' ) ),
		'euclid' => array( array( 'dr1\.[a-z0-9_]+', 'data' ), array( 'tap_schema\.(?:columns|tables)', 'schema' ) ),
	);
	if ( ! is_string( $service ) || ! isset( $tables[ $service ] ) ) { return 'unknown service'; }
	if ( ! is_string( $q ) || strlen( $q ) > EUZOOM_MAX_LEN || preg_match( '/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/', $q ) ) { return 'length or control characters'; }
	if ( preg_match( '~;|--|/\*|\*/|\\\\~', $q ) ) { return 'comment, separator or escape'; }
	if ( ! preg_match( '/^\s*SELECT\s/i', $q ) || preg_match_all( '/\bSELECT\b/i', $q ) !== 1 ) { return 'not a single SELECT'; }
	if ( preg_match( '/\b(UNION|INTERSECT|EXCEPT)\b/i', $q ) ) { return 'set operation'; }
	$top = preg_match( '/\bTOP\s+(\d+)\b/i', $q, $m ) ? (int) $m[1] : null;
	if ( $top !== null && $top > EUZOOM_MAX_TOP ) { return 'TOP too large'; }
	if ( ! preg_match( '/\bFROM\b(.*?)(?:\bWHERE\b|\bORDER\b|\bGROUP\b|\bHAVING\b|$)/is', $q, $c ) || strpos( $c[1], ',' ) !== false ) { return 'no FROM clause or implicit join'; }
	if ( ! preg_match_all( '/\b(?:FROM|JOIN)\s+"?([A-Za-z0-9_.]+)"?/i', $q, $names ) ) { return 'no table'; }
	$kinds = array();
	foreach ( $names[1] as $n ) {
		$hit = false;
		foreach ( $tables[ $service ] as $t ) {
			if ( preg_match( '/^(?:' . $t[0] . ')$/i', $n ) ) { $kinds[ $t[1] ] = true; $hit = true; break; }
		}
		if ( ! $hit ) { return 'table not allowed'; }
	}
	if ( isset( $kinds['data'] ) ) {
		$n = preg_match_all( "/CIRCLE\s*\(\s*'[A-Za-z0-9]+'\s*,\s*[-+0-9.eE]+\s*,\s*[-+0-9.eE]+\s*,\s*([0-9.eE+]+)\s*\)/i", $q, $r );
		if ( ! preg_match( '/\bCONTAINS\s*\(/i', $q ) || ! $n ) { return 'data tables need a cone search'; }
		$max = array( 'simbad' => 0.5, 'ned' => 0.5, 'euclid' => 0.5 );         // degrees; the viewer clips all its cones to 0.5 (Euclid is queried only below 5 arcmin field of view)
		foreach ( $r[1] as $rad ) { if ( (float) $rad > $max[ $service ] ) { return 'cone too large'; } }
	}
	if ( isset( $kinds['ident'] ) && ! preg_match( '/\bWHERE\s+oidref\s*=\s*\d+\s*$/i', $q ) ) { return 'ident needs oidref = number'; }
	if ( isset( $kinds['schema'] ) && ( $top === null || $top > 2000 ) ) { return 'schema query needs TOP <= 2000'; }
	return null;
}

/** MAXREC to forward: what was asked, never more than EUZOOM_MAX_REC, and EUZOOM_MAX_REC when nothing (valid) was asked. */
function euzoom_max_rec( $value ) {
	return ( $value !== null && ctype_digit( (string) $value ) && (int) $value > 0 ) ? min( EUZOOM_MAX_REC, (int) $value ) : EUZOOM_MAX_REC;
}
