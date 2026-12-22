"""Qué palabras son nombres de personas, para que no salgan de la máquina (C-0594, decisión 520).

El juez del vocabulario del dictado recibe una lista de palabras sueltas, y ahí
no puede ir nadie. Esta lista es la segunda red: la primera es que ninguna
palabra con sólo la inicial en mayúscula sale nunca (`vocabulario.puede_salir`),
que es como Whisper escribe los nombres. Lo que queda es el nombre escrito a
mano en minúscula, y eso lo cubren estos comunes y las personas que el hub
conoce. Un nombre raro escrito en minúscula y que no esté en ninguna de las dos
pasaría: es una red, no una garantía (regla 22).
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

#: Nombres y apellidos corrientes, sin tildes y en minúscula. Genéricos: viajan al producto.
COMUNES = frozenset("""
aaron abel abigail abraham adan adela adolfo adrian adriana agustin aida alan alba alberto aldo alejandra alejandro
alex alexa alexis alfonso alfredo alicia alma alonso alvaro amalia amanda amelia amparo ana andrea andres angel angela
angeles angelica antonia antonio araceli ariadna ariana ariel armando arturo aurelio aurora axel barbara beatriz belen
benito benjamin bernardo bertha betty blanca brandon brenda brian bruno bryan camila camilo carla carlos carmen carolina
catalina cecilia celia cesar christian cintia clara claudia claudio concepcion consuelo cristian cristina cristobal
cynthia dafne daisy dalia damian daniela dario david debora delia denisse derek diana diego dolores domingo dora
dulce edgar edith edmundo eduardo efrain elena elias elisa elizabeth eloisa elsa elvira emilia emiliano emilio emma
emmanuel enrique erica erick ericka erik erika ernesto esmeralda esperanza esteban estefania estela esther eugenia
eugenio eva evelyn ezequiel fabian fabiola fatima federico felipe felix fermin fernanda fernando fidel flor florencia
francisca francisco frida gabriel gabriela gael genaro georgina gerardo german gilberto gisela gloria gonzalo grecia
gregorio griselda guadalupe guillermo gustavo hector helena heriberto hernan hilda homero horacio hugo humberto ian
ignacio ileana imelda ines ingrid irene iris irma isaac isabel isabella ismael israel itzel ivan ivette ivonne jacobo
jacqueline jaime janet javier jazmin jennifer jeronimo jessica jesus jimena joan joaquin joel john johnny jonathan
jorge jose josefina joshua josue juan juana juanita julia julian juliana julieta julio karen karina karla katia kathy
kevin kenia laura leandro leonardo leonel leonor leslie leticia lidia liliana lizbeth lizeth lola lorena lorenzo lourdes
lucas lucero lucia luciana luis luisa luz magdalena manuel manuela marcela marcelo marco marcos margarita maria mariana
mariano maribel maricela mariel marina mario marisol marlene marta martha martin mateo matias mauricio mauro maximiliano
maya mayra melanie melina melisa melissa mercedes michael michelle miguel milagros minerva miranda miriam misael moises
monica monserrat montserrat myriam nadia nancy naomi natalia nayeli nelly nestor nicolas noe noel noelia noemi nora
norberto norma octavio ofelia olga oliver olivia omar orlando oscar osvaldo pablo paloma pamela paola patricia patricio
paul paula paulina pedro perla pilar priscila rafael ramiro ramon raquel raul rebeca regina renata rene reynaldo ricardo
rigoberto rita roberto rocio rodolfo rodrigo rogelio roman romina ronaldo rosa rosario roxana ruben ruth sabrina salma
salvador samantha samuel sandra santiago sara saul sebastian sergio silvia simon sofia soledad sonia stephanie susana
tamara tania tatiana teodoro teresa thomas tomas trinidad ulises uriel valentina valeria vanessa vera veronica vicente
victor victoria violeta virginia viviana walter wendy william ximena xochitl yadira yael yahir yamile yaneth yesenia
yolanda yuliana yvonne zaira zoe
jenny kimberly hannah wilfrido wenceslao keyla keila kelly kimi kike yazmin yasmin wilson walther washington wenceslada
whitney katherine katherin kathia kati kristian kristina kristel kassandra viky vicki rocky eric derick frederick patrick
yadhira yair yamileth yanet yazmina yeni yessica yulissa zuleyma zulema heidi hanna sarah deborah judith edith ruth meredith
elliot matthew scott jeff geoffrey phil ralph randy sally peggy betsy debbie jimmy tommy bobby danny kenny lenny penny
lalo memo nacho paco pancho pepe quique toño tono beto chava chucho gaby lety lupe mely moni pao vale vicky
acosta aguilar aguirre alvarado alvarez arellano arias avila ayala barrera bautista benitez bravo cabrera calderon
camacho campos cardenas carrillo castaneda castillo castro cervantes chavez contreras cordova corona coronado correa cortes
cruz delgado diaz dominguez duran escobar espinosa espinoza estrada fernandez figueroa flores franco fuentes galindo
gallegos galvan garcia garza gomez gonzalez guerra guerrero gutierrez guzman hernandez herrera huerta ibarra jimenez juarez
lara leon lopez lozano luna macias maldonado marin marquez martinez medina mejia mendez mendoza meza miranda molina montes
montoya mora morales moreno munoz murillo navarro nieto nunez ochoa ojeda orozco ortega ortiz osorio pacheco padilla palacios
parra paz pena peralta perez pineda ponce quintero ramirez ramos rangel resendiz reyes rico rios rivas rivera robles
rocha rodriguez rojas romero rosales rosas rubio ruiz salas salazar salinas sanchez sandoval santana santos segura serrano
silva solis soriano sosa soto suarez tapia tellez torres trejo trevino trujillo valdez valencia valenzuela vargas vasquez
vazquez vega velasco velazquez vera vidal villa villanueva villarreal villegas zamora zapata zarate zavala zuniga
""".split())


def llana(palabra: str) -> str:
    """En minúscula y sin tildes: «Peña» y «pena» son la misma."""
    return "".join(c for c in unicodedata.normalize("NFD", palabra.casefold()) if not unicodedata.combining(c))


def conocidas() -> frozenset[str]:
    """Las palabras de los nombres y apodos de quien el hub conoce: las personas
    de la memoria del secretario, las del canal de consulta, las de los encargos y
    el usuario de esta máquina, que suele ser su nombre. Lanza si algo no se deja leer: quien vaya a mandar una lista fuera
    no la manda a medias de comprobar."""
    from . import db
    from .secretario import memoria

    textos: list[str] = [Path.home().name]
    con = db.abrir()
    try:
        for tabla in ("canal_usuario", "encargo_persona"):
            for f in con.execute(f"SELECT nombre, alias, username FROM {tabla}"):
                textos += [str(x or "") for x in f]
    finally:
        con.close()
    con = memoria.abrir_lectura()
    if con is not None:
        try:
            for f in con.execute("SELECT nombre, alias FROM persona"):
                textos += [f["nombre"] or "", *map(str, json.loads(f["alias"] or "[]"))]
        finally:
            con.close()
    return frozenset(llana(p) for t in textos for p in re.findall(r"[^\W\d_]+", t))
