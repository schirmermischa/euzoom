( function ( wp ) {
	var el = wp.element.createElement, TextControl = wp.components.TextControl, PanelBody = wp.components.PanelBody;
	wp.blocks.registerBlockType( 'euzoom/viewer', {
		title: 'EuZoom image', icon: 'visibility', category: 'media',
		description: 'Zoomable gigapixel astronomical image with WCS coordinates and SIMBAD/NED overlays.',
		edit: function ( props ) {
			var a = props.attributes;
			function field( key, label, help ) {
				return el( TextControl, { label: label, help: help, value: a[ key ], onChange: function ( v ) { var o = {}; o[ key ] = v; props.setAttributes( o ); } } );
			}
			return el( wp.element.Fragment, null,
				el( wp.blockEditor.InspectorControls, null, el( PanelBody, { title: 'EuZoom', initialOpen: true },
					field( 'name', 'Dataset name', 'Folder in wp-content/uploads/euzoom/' ),
					field( 'src', 'or full tiles URL', 'Overrides the name' ),
					field( 'height', 'Height', 'e.g. 650px or 80vh' ),
					field( 'catalogs', 'Catalogs', 'simbad,ned (empty to disable)' ),
					field( 'title', 'Title', 'Defaults to the title stored in the tiles' ) ) ),
				el( 'div', { style: { padding: '2em', background: '#05070a', color: '#9fb0c3', textAlign: 'center', borderRadius: 4 } },
					'EuZoom: ' + ( a.src || a.name || 'set a dataset name in the sidebar' ) ) );
		},
		save: function () { return null; }
	} );
} )( window.wp );
